"""Run-scoped artifact storage.

A :class:`RunArtifacts` owns one run directory under the artifacts root. It
creates the run manifest, writes evidence into per-checklist-item phase
directories, and records every artifact in the manifest so each screenshot,
detection, and log is attributable to the checklist item it validates.

Layout::

    <root>/<run_id>/
      manifest.json
      items/<checklist-item-id>/<phase>/
        001-step.png
        002-step.json

Evidence is indexed in ``manifest.tests`` as item records::

    {
      "id": "brightness.balanced_max",
      "status": "passed",
      "summary": "...",
      "metadata": {...},
      "evidence": [
        {
          "item": "brightness.balanced_max",
          "path": "items/.../before/001-step.png",
          "kind": "screenshot",
          "phase": "before",
          "step": "open_power_panel",
          "created": "2026-10-23T14:05:00Z",
          "source": "Screenshot from ....png",
          "metadata": {...}
        }
      ]
    }

The manifest is rewritten atomically after every change, so evidence survives
failures and reboots. Retention is applied only when explicitly requested by
``finalize``.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from .manifest import (
    STATUS_FAILED,
    STATUS_PASSED,
    STATUS_UNKNOWN,
    Manifest,
    durable_write_text,
    load_manifest,
    write_manifest,
)
from .retention import RetentionPlan, RetentionResult, apply_retention

STATUS_SKIPPED = "skipped"
ITEM_STATUSES = frozenset(
    {STATUS_PASSED, STATUS_FAILED, STATUS_SKIPPED, STATUS_UNKNOWN}
)

__all__ = [
    "ArtifactError",
    "ITEM_STATUSES",
    "RunArtifacts",
    "SavedArtifact",
    "STATUS_SKIPPED",
    "preserve_capture",
]


class ArtifactError(RuntimeError):
    """Raised when an artifact cannot be created or recorded."""


@dataclass(frozen=True)
class SavedArtifact:
    path: Path
    relative_path: str
    kind: str
    phase: str
    step: str | None
    created: datetime


def _isoformat(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _new_run_id(now: datetime) -> str:
    return f"{now.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(3)}"


def _component(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ArtifactError(f"{field} must be a non-empty string")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    if cleaned in {"", ".", ".."}:
        raise ArtifactError(f"invalid {field}: {value!r}")
    if cleaned.startswith("."):
        cleaned = "_" + cleaned.lstrip(".")
    return cleaned[:128]


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    index = 2
    while True:
        candidate = path.with_name(f"{path.stem}-{index}{path.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def _next_sequence(directory: Path) -> int:
    highest = 0
    for child in directory.iterdir():
        match = re.match(r"(\d+)-", child.name)
        if match:
            highest = max(highest, int(match.group(1)))
    return highest + 1


def _unserializable_path(payload: object, *, path: str = "$") -> str | None:
    """The JSON path of the first value `json.dumps` cannot write, or None if all of it can.

    Exists because the bare failure is unreadable.  Measured on 2026-12-22: a COSMIC Settings item
    died with `TypeError: Object of type Word is not JSON serializable` and nothing in the message
    said *which* field held the OCR word, so the same bug had to be found in four call sites by
    reading code.  A path like `$.ocr_line[2]` names the field instead.
    """
    if payload is None or isinstance(payload, (str, bool, int, float)):
        return None
    if isinstance(payload, dict):
        for key, value in payload.items():
            found = _unserializable_path(value, path=f"{path}.{key}")
            if found:
                return found
        return None
    if isinstance(payload, (list, tuple)):
        for index, value in enumerate(payload):
            found = _unserializable_path(value, path=f"{path}[{index}]")
            if found:
                return found
        return None
    return path


def _json_text(payload: dict[str, Any], *, item_id: str, phase: str, kind: str) -> str:
    """Serialize an evidence payload, or say exactly which field is not serializable."""
    try:
        return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    except TypeError as error:
        path = _unserializable_path(payload)
        raise ArtifactError(
            f"{kind} payload for {item_id}/{phase} is not JSON serializable"
            + (f" at {path}" if path else "")
            + f" ({error}). Convert the value where it is built - a dataclass record has as_dict(),"
            " a tuple of numbers needs list() - rather than dropping the evidence."
        ) from error


def _derive_status(items: Sequence[dict[str, Any]]) -> str:
    """Roll item statuses up to a run status.

    ``unknown`` is deliberately non-passing: a run with unresolved items
    (an interrupted or crashed run leaves entries behind) must not count as
    passed, or ``KeepFailures`` retention deletes its evidence.
    """
    statuses = {entry.get("status") or STATUS_UNKNOWN for entry in items}
    if STATUS_FAILED in statuses:
        return STATUS_FAILED
    if STATUS_UNKNOWN in statuses:
        return STATUS_UNKNOWN
    if STATUS_PASSED in statuses:
        return STATUS_PASSED
    return STATUS_UNKNOWN


class RunArtifacts:
    def __init__(self, root: Path, run_dir: Path, manifest: Manifest) -> None:
        self.root = Path(root)
        self.run_dir = Path(run_dir)
        self.manifest = manifest
        #: Node id of the test that is running, set by ``conftest.py`` before
        #: each test and recorded on every evidence entry it creates.  A
        #: multi-boot test creates its first entry on the boot *before* its
        #: verdict exists, so the entry has to carry the test's identity with it
        #: or nothing can ever mark it: the run of 2026-12-11 left twelve
        #: transition entries ``unknown`` although all twelve tests passed, which
        #: in turn made the whole run ``unknown`` (``_derive_status``).
        self.current_test: str | None = None

    @classmethod
    def create(
        cls,
        root: Path | str,
        *,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> RunArtifacts:
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        now = now or datetime.now(tz=timezone.utc)
        run_id = _component(run_id or _new_run_id(now), "run id")
        run_dir = root / run_id
        run_dir.mkdir()
        manifest = Manifest(
            run_id=run_id,
            created=now,
            metadata=dict(metadata or {}),
        )
        write_manifest(run_dir, manifest)
        return cls(root, run_dir, manifest)

    @classmethod
    def load(cls, run_dir: Path | str, *, root: Path | str | None = None) -> RunArtifacts:
        run_dir = Path(run_dir)
        manifest = load_manifest(run_dir)
        if manifest is None:
            raise ArtifactError(f"no readable manifest in {run_dir}")
        if not manifest.run_id:
            manifest.run_id = run_dir.name
        return cls(Path(root) if root is not None else run_dir.parent, run_dir, manifest)

    @property
    def run_id(self) -> str:
        return self.manifest.run_id

    @property
    def items(self) -> tuple[str, ...]:
        return tuple(entry.get("id", "") for entry in self.manifest.tests)

    def item_dir(self, item_id: str) -> Path:
        item_id = _component(item_id, "item id")
        return self.run_dir / "items" / item_id

    def phase_dir(self, item_id: str, phase: str, *, create: bool = True) -> Path:
        item_id = _component(item_id, "item id")
        phase = _component(phase, "phase")
        directory = self.item_dir(item_id) / phase
        if create:
            directory.mkdir(parents=True, exist_ok=True)
        return directory

    def record_item(
        self,
        item_id: str,
        *,
        status: str | None = None,
        summary: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        item_id = _component(item_id, "item id")
        entry = self._item(item_id)
        if status is not None:
            normalized = status.strip().lower()
            if normalized not in ITEM_STATUSES:
                raise ArtifactError(f"invalid item status: {status!r}")
            entry["status"] = normalized
        if summary is not None:
            entry["summary"] = summary
        if metadata:
            entry.setdefault("metadata", {}).update(metadata)
        self._save()

    def save_screenshot(
        self,
        item_id: str,
        phase: str,
        source: Path | str,
        *,
        step: str | None = None,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
        move: bool = True,
    ) -> SavedArtifact:
        source = Path(source)
        if not source.is_file():
            raise ArtifactError(f"screenshot source does not exist: {source}")
        item_id, phase = self._normalize(item_id, phase)
        destination = self._destination(
            item_id,
            phase,
            name=name,
            step=step,
            kind="screenshot",
            suffix=source.suffix or ".png",
        )
        if source.resolve() != destination.resolve():
            if source.is_file():
                if move:
                    shutil.move(str(source), str(destination))
                else:
                    shutil.copy2(source, destination)
            else:
                # Source missing (already moved?) — skip.
                import sys
                print(f"[save_screenshot] source missing: {source}", file=sys.stderr, flush=True)
        return self._record(
            item_id,
            phase,
            destination,
            kind="screenshot",
            step=step,
            metadata=metadata,
            source_name=source.name,
        )

    def save_detection(
        self,
        item_id: str,
        phase: str,
        payload: dict[str, Any],
        *,
        step: str | None = None,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> SavedArtifact:
        text = _json_text(payload, item_id=item_id, phase=phase, kind="detection")
        return self._save_text(
            item_id,
            phase,
            text,
            kind="detection",
            suffix=".json",
            step=step,
            name=name,
            metadata=metadata,
        )

    def save_text(
        self,
        item_id: str,
        phase: str,
        text: str,
        *,
        step: str | None = None,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
        suffix: str = ".txt",
    ) -> SavedArtifact:
        return self._save_text(
            item_id,
            phase,
            text,
            kind="text",
            suffix=suffix,
            step=step,
            name=name,
            metadata=metadata,
        )

    def save_state(
        self,
        item_id: str,
        phase: str,
        state: dict[str, Any],
        *,
        step: str = "state",
    ) -> SavedArtifact:
        """Persist a named state document for resume/transition bookkeeping."""
        text = _json_text(state, item_id=item_id, phase=phase, kind="state")
        return self._save_text(item_id, phase, text, kind="state", suffix=".json", step=step, name=None, metadata=None)

    def load_state(self, item_id: str, phase: str = "state") -> dict[str, Any] | None:
        """Load the newest persisted state document for an item/phase, if any."""
        directory = self.phase_dir(item_id, phase, create=False)
        if not directory.is_dir():
            return None
        candidates = sorted(
            (path for path in directory.iterdir() if path.is_file() and path.suffix == ".json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        if not candidates:
            return None
        try:
            loaded = json.loads(candidates[0].read_text(encoding="utf-8"))
            return loaded if isinstance(loaded, dict) else None
        except Exception:
            return None

    def finalize(
        self,
        *,
        status: str | None = None,
        summary: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        retention_plan: RetentionPlan | None = None,
        protected: Sequence[str] = (),
        now: datetime | None = None,
    ) -> RetentionResult | None:
        if metadata:
            self.manifest.metadata.update(metadata)
        if summary is None:
            summary = self._summary()
        if status is None:
            status = _derive_status(self.manifest.tests)
        else:
            status = status.strip().lower()
            if status not in {STATUS_PASSED, STATUS_FAILED, STATUS_UNKNOWN}:
                raise ArtifactError(f"invalid run status: {status!r}")
        self.manifest.status = status
        self.manifest.summary = summary
        self._save()
        if retention_plan is None:
            return None
        return apply_retention(
            self.root,
            retention_plan,
            current_run_id=self.run_id,
            protected=protected,
            now=now,
        )

    def _normalize(self, item_id: str, phase: str) -> tuple[str, str]:
        return _component(item_id, "item id"), _component(phase, "phase")

    def _item(self, item_id: str) -> dict[str, Any]:
        for entry in self.manifest.tests:
            if entry.get("id") == item_id:
                entry.setdefault("metadata", {})
                entry.setdefault("evidence", [])
                self._note_test(entry)
                return entry
        entry = {
            "id": item_id,
            "status": STATUS_UNKNOWN,
            "summary": "",
            "metadata": {},
            "evidence": [],
        }
        self._note_test(entry)
        self.manifest.tests.append(entry)
        return entry

    def _note_test(self, entry: dict[str, Any]) -> None:
        """Record which pytest item is writing this entry, if one is running.

        The name is ``tests`` rather than one name because the relationship is
        many-to-one on purpose: the twelve GUI graphics transitions deliberately
        share the item id ``gui.graphics_transitions``, and one test can write
        under several ids.  It is what lets a verdict be attached to evidence
        that was written on an earlier boot - see :attr:`current_test`.
        """
        nodeid = self.current_test
        if not nodeid:
            return
        recorded = entry.setdefault("tests", [])
        if nodeid not in recorded:
            recorded.append(nodeid)

    def _destination(
        self,
        item_id: str,
        phase: str,
        *,
        name: str | None,
        step: str | None,
        kind: str,
        suffix: str,
    ) -> Path:
        directory = self.phase_dir(item_id, phase)
        if name:
            base = Path(name)
            stem = _component(base.stem, "artifact name")
            suffix = base.suffix or suffix
        else:
            sequence = _next_sequence(directory)
            label = _component(step or kind, "step")
            stem = f"{sequence:03d}-{label}"
        return _unique(directory / f"{stem}{suffix}")

    def _save_text(
        self,
        item_id: str,
        phase: str,
        text: str,
        *,
        kind: str,
        suffix: str,
        step: str | None,
        name: str | None,
        metadata: dict[str, Any] | None,
    ) -> SavedArtifact:
        item_id, phase = self._normalize(item_id, phase)
        destination = self._destination(
            item_id,
            phase,
            name=name,
            step=step,
            kind=kind,
            suffix=suffix,
        )
        # Durable + atomic: ``save_state`` documents drive the reboot phase
        # machine, and a hard reboot right after this write must not lose it
        # (a lost state document rolls the phase back to "start", which
        # re-switches graphics, re-reboots, and silently re-runs completed
        # work).
        durable_write_text(destination, text)
        return self._record(
            item_id,
            phase,
            destination,
            kind=kind,
            step=step,
            metadata=metadata,
        )

    def _record(
        self,
        item_id: str,
        phase: str,
        destination: Path,
        *,
        kind: str,
        step: str | None,
        metadata: dict[str, Any] | None,
        source_name: str | None = None,
    ) -> SavedArtifact:
        created = datetime.now(tz=timezone.utc)
        relative = destination.relative_to(self.run_dir).as_posix()
        entry = self._item(item_id)
        entry["evidence"].append(
            {
                "item": item_id,
                "path": relative,
                "kind": kind,
                "phase": phase,
                "step": step,
                "created": _isoformat(created),
                "source": source_name,
                "metadata": dict(metadata or {}),
            }
        )
        self._save()
        return SavedArtifact(
            path=destination,
            relative_path=relative,
            kind=kind,
            phase=phase,
            step=step,
            created=created,
        )

    def _summary(self) -> dict[str, Any]:
        counts: dict[str, Any] = {}
        for entry in self.manifest.tests:
            status = entry.get("status", STATUS_UNKNOWN)
            counts[status] = counts.get(status, 0) + 1
        counts["total"] = len(self.manifest.tests)
        return counts

    def _save(self) -> None:
        write_manifest(self.run_dir, self.manifest)


def preserve_capture(
    artifacts: "RunArtifacts | None",
    item_id: str | None,
    phase: str,
    step: str,
    *,
    full: Path | str | None = None,
    active: Path | str | None = None,
    annotated: Path | str | None = None,
    detection: dict[str, Any] | None = None,
) -> None:
    """Move everything a vision model was shown into the run's artifact bundle.

    Every capture handed to a model is evidence - including the attempts that
    produced no usable answer, which are exactly the ones a later reader needs in
    order to attribute a wrong verdict.  A scratch directory does not qualify as
    preserved: these runs reboot the machine twenty-plus times and ``/tmp`` does
    not survive them, so an image that only lives there is gone before anyone can
    look at it.

    Saves the raw screenshot, the active-display crop that was actually sent to
    the model, the Set-of-Mark annotation if one was made, and a detection
    document holding the prompt, the reply and the outcome.  Files are moved, not
    copied, so scratch stays small and each image exists in exactly one place.

    Never raises: losing an artifact must not change a verdict.  It does report
    every loss, and says so loudly when there is no artifact store at all, since
    that is the one case where evidence is being silently thrown away.
    """
    import sys

    def image_path(value: Any) -> Path | None:
        """The file behind one of this function's image arguments.

        A capture travels through this package as the `Screenshot` its backends return, and a caller
        hands on what it was given, so `Path(value)` is not safe here: measured 2026-12-24,
        `probes/display_rearrange_drag.py` passed the screenshot the workflow had handed it and this
        line raised `TypeError: argument should be a str or an os.PathLike object where __fspath__
        returns a str, not 'Screenshot'` - from inside a function documented as never raising, which
        is how a bookkeeping call came to end a measurement run.
        """
        if value is None or value == "":
            return None
        try:
            return Path(getattr(value, "path", value))
        except (TypeError, ValueError) as exc:
            print(f"[artifacts] {item_id}/{phase}/{step}: not a file reference: {value!r} ({exc})",
                  file=sys.stderr, flush=True)
            return None

    images = (
        ("screenshot", f"{step}_full", image_path(full)),
        ("active crop", f"{step}_active", image_path(active)),
        ("SoM annotation", f"{step}_som", image_path(annotated)),
    )

    if artifacts is None or not item_id:
        thrown = [str(path) for _, _, path in images if path]
        if thrown or detection is not None:
            print(
                f"[artifacts] NO ARTIFACT STORE for {item_id!r}/{phase}: vision "
                f"input is NOT being preserved: "
                f"{', '.join(thrown) if thrown else 'detection payload'}",
                file=sys.stderr,
                flush=True,
            )
        return

    for label, step_name, path in images:
        if not path:
            continue
        source = path
        if not source.is_file():
            print(f"[artifacts] {label} missing, nothing to preserve: {source}",
                  file=sys.stderr, flush=True)
            continue
        try:
            artifacts.save_screenshot(item_id, phase, source, step=step_name)
        except Exception as exc:
            print(f"[artifacts] FAILED to preserve {label} {source}: {exc}",
                  file=sys.stderr, flush=True)

    if detection is not None:
        try:
            artifacts.save_detection(item_id, phase, detection, step=step)
        except Exception as exc:
            print(f"[artifacts] FAILED to preserve detection payload for "
                  f"{item_id}/{phase}/{step}: {exc}", file=sys.stderr, flush=True)
