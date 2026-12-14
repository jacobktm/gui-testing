#!/usr/bin/env python3
"""Ask whether a finished run's verdicts are supported by their own evidence.

    python3 scripts/audit_bundle.py artifacts/<bundle>

A green report says what the harness concluded.  This says whether each
conclusion has evidence behind it, reconstructed from the bundle rather than
from the log: the command sequence, the value measured before a change and after
it, the time gap a reboot would leave, and whether the GUI items kept the frames
and model answers they were decided on.  Read-only.

It looks for the ways a pass can be unearned:

- **precondition never established** - a transition or "level drops" item whose
  first measurement is not what the item claims to start from, or which records
  only the after value.  `brightness.balanced_max` recorded `7/19` with no
  before value on 2026-12-11: the assertion "<= 60% after switching to balanced"
  is also satisfied by a backlight that was already low, so the artifact could
  not tell a real drop from a silently failed set-to-maximum.
- **no action recorded** - a change item with no command that changes anything.
- **no reboot where one is required** - a graphics-mode pair completed in seconds.
- **GUI item decided without its frames** - no screenshot or model answer kept.
- **evidence that cannot be read** - a manifest row naming an artifact that is not
  on disk, or artifacts no manifest row claims.

Exit status is 0 when nothing is flagged, 1 when something is: it is meant to run
in front of a human who is about to believe a report.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
import time
from datetime import datetime

# A graphics mode change only takes effect across a boot, so any pair that
# completed faster than this did not contain one.  A cold boot of the machines
# this harness drives is well past a minute by the time the display server is up.
MIN_REBOOT_SECONDS = 60

# The other end of the same clock: the longest silence between two artifacts that
# a running suite explains.  A boot plus the desktop coming back costs a few
# minutes; beyond this the machine was switched off, frozen, or held at a firmware
# prompt, and every later verdict was measured on a machine that had been sitting
# unattended.  See `resume/outage.txt`, which the resume wrapper writes when it
# happens, and docs/cosmic-platform.md for the case that motivated it.
MAX_EXPECTED_GAP_SECONDS = 1800

# Item names that mean "something changed", and so need an action recorded.
CHANGE_ITEM = re.compile(r"(\w+)_to_(\w+)")


def _commands_in(path: str) -> list[tuple[float, str, str, object]]:
    """(mtime, command line, stdout, returncode) for every command artifact."""
    out = []
    for root, _, names in os.walk(path):
        for name in names:
            full = os.path.join(root, name)
            if not name.endswith(".json"):
                continue
            try:
                data = json.load(open(full, errors="replace"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and "command" in data:
                out.append((
                    os.path.getmtime(full),
                    " ".join(data.get("command") or []),
                    (data.get("stdout") or "").strip(),
                    data.get("returncode"),
                ))
    out.sort()
    return out


def _media_count(path: str) -> tuple[int, int]:
    """(screenshots, model detections) kept under one item directory."""
    shots = detections = 0
    for root, _, names in os.walk(path):
        for name in names:
            lower = name.lower()
            if lower.endswith((".png", ".jpg", ".jpeg")):
                shots += 1
            elif lower.endswith(".json"):
                try:
                    data = json.load(open(os.path.join(root, name), errors="replace"))
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict) and any(
                    key in data for key in ("llm_response", "response", "elements", "prompt")
                ):
                    detections += 1
    return shots, detections


def audit(bundle: str) -> int:
    items_dir = os.path.join(bundle, "items")
    manifest_path = os.path.join(bundle, "manifest.json")
    if not os.path.isdir(items_dir) or not os.path.exists(manifest_path):
        print(f"not a run bundle (no items/ or manifest.json): {bundle}", file=sys.stderr)
        return 2

    manifest = json.load(open(manifest_path, errors="replace"))
    rows = manifest.get("tests", [])
    status = {r.get("id"): r.get("status") for r in rows}
    evidence = [(r.get("id"), e.get("path")) for r in rows for e in r.get("evidence", [])]

    flags: list[str] = []
    notes: list[str] = []

    # The workflows keep the action/state of a step in one directory and its
    # visual verification in a sibling: `cli.graphics_transition.hybrid_to_nvidia`
    # holds the CLI queries and `...hybrid_to_nvidia.gui` holds the frames the GUI
    # half was decided on, and the GUI profile steps pair the same way with
    # `...detect.<n>`.  Judging those directories separately accuses a step of
    # having no screenshot when its screenshot is one directory over, so evidence
    # is gathered per step first and judged once.
    dirs = [d for d in sorted(os.listdir(items_dir)) if os.path.isdir(os.path.join(items_dir, d))]
    groups: dict[str, list[str]] = {}
    for d in dirs:
        base = re.sub(r"\.(gui|detect(\.\w+)?)$", "", d)
        groups.setdefault(base, []).append(d)

    print(f"{'step':52s} {'status':8s} {'declared':22s} {'before':12s} {'after':12s} "
          f"{'span_s':>6s} {'acts':>4s} {'shot':>4s} {'model':>5s}")

    for item, members in groups.items():
        # A step can exist only as a modifier directory (its `.gui` or `.detect.n`
        # half, with no base directory of its own); its evidence is still real, so
        # it is judged like any other step rather than skipped.
        commands: list[tuple[float, str, str, object]] = []
        shots = detections = 0
        texts: list[str] = []
        for member in members:
            member_path = os.path.join(items_dir, member)
            commands += _commands_in(member_path)
            member_shots, member_detections = _media_count(member_path)
            shots += member_shots
            detections += member_detections
            texts += [
                os.path.join(root, n)
                for root, _, names in os.walk(member_path) for n in names if n.endswith(".txt")
            ]
            if member != item and status.get(member) not in (None, status.get(item)):
                notes.append(f"{member}: status {status.get(member)!r} differs from its step {item}")
        commands.sort()

        match = CHANGE_ITEM.search(item)
        source, target = (match.group(1), match.group(2)) if match else (None, None)

        queries = [c for c in commands if re.search(r"(graphics|profile)$", c[1].strip())]
        actions = [c for c in commands if re.search(r"(graphics|profile)\s+\w+$", c[1].strip())]
        before = queries[0][2] if queries else None
        after = queries[-1][2] if queries else None
        span = round(commands[-1][0] - commands[0][0]) if len(commands) > 1 else 0
        declared = f"{source}->{target}" if source else ""

        print(f"{item[:52]:52s} {str(status.get(item, '?'))[:8]:8s} {declared[:22]:22s} "
              f"{str(before)[:12]:12s} {str(after)[:12]:12s} {span:6d} {len(actions):4d} "
              f"{shots:4d} {detections:5d}")

        if status.get(item) not in ("passed", "failed", "skipped"):
            flags.append(f"{item}: no manifest row (evidence nobody will read)")
            continue
        if status.get(item) != "passed":
            continue

        if source and before and before != source:
            flags.append(
                f"{item}: claims a {source}->{target} transition but measured "
                f"{before!r} before acting"
            )
        if target and after and after != target:
            flags.append(f"{item}: ended in {after!r}, not the declared target {target}")
        if source and not actions and not shots and not detections and not item.startswith("gui."):
            # A GUI-driven step changes state with input injection, so the absence
            # of a command artifact is normal there - but it must have left frames.
            flags.append(f"{item}: change item with no command and no input-driven evidence")
        if source and target and "graphics" in item and span and span < MIN_REBOOT_SECONDS:
            flags.append(
                f"{item}: graphics pair finished in {span}s - too short to have contained "
                "the reboot the mode change needs"
            )
        has_visual_rows = any(
            re.search(r"\.(gui|detect(\.\w+)?)$", str(row.get("id"))) for row in rows
        )
        if "gui" in item and not shots:
            if has_visual_rows and not source:
                # A roll-up row (no source->target of its own) is decided by the
                # per-transition halves, which keep their frames under their own
                # ids: the evidence is in the bundle, just not under this row.
                notes.append(f"{item}: no frames under this row; the frames live in the paired "
                             "per-transition rows (.gui / .detect.n)")
            else:
                flags.append(f"{item}: GUI item with no screenshot kept")
        if "gui" in item and not detections:
            if has_visual_rows and not source:
                pass
            else:
                flags.append(f"{item}: GUI item decided without a model answer")

        bodies = [(os.path.basename(t), open(t, errors="replace").read()) for t in texts]

        if item.startswith("gui.") and source and not queries and not any("after=" in b for _, b in bodies):
            # A GUI step is decided by a readback somewhere: the model's frame, and
            # the daemon's own answer.  Neither being in the bundle means the row's
            # verdict rests on the log line alone, which is what the six GUI profile
            # transitions did until the workflow started saving the CLI readback.
            flags.append(
                f"{item}: change step keeps frames but no readback of the value it claims "
                "to have set - the deciding number is only in the run log"
            )

        # A "level moves" assertion is only meaningful with both ends recorded.
        # Only applied to steps that assert a change: `brightness.get` records one
        # level and that is the whole point of it.  A before/after pair split
        # across two files counts, which is how the reboot items record it.
        paired = any("before" in name.lower() or "before" in body.lower() for name, body in bodies) and \
                 any("after" in name.lower() or "after" in body.lower() for name, body in bodies)
        asserts_a_change = bool(re.search(r"_(max|min)$|preserved|restart|recover", item)) or bool(source)
        if asserts_a_change and not paired:
            for name, body in bodies:
                if re.search(r"brightness=|after=|\bpct\b|%", body) and not re.search(r"\bbefore=", body):
                    flags.append(
                        f"{item}: {name} records no starting value - a threshold on the "
                        "level alone is also met by a level that never moved"
                    )

    missing = [(n, p) for n, p in evidence if p and not os.path.exists(os.path.join(bundle, p))]
    for n, p in missing:
        flags.append(f"{n}: manifest names {p}, which is not on disk")

    on_disk = {
        os.path.relpath(os.path.join(root, n), bundle)
        for root, _, names in os.walk(items_dir) for n in names
    }
    orphans = sorted(on_disk - {p for _, p in evidence})
    if orphans:
        notes.append(f"{len(orphans)} artifact file(s) not referenced by any manifest row")
        for o in orphans[:10]:
            notes.append(f"  {o}")

    # The run's own timeline, which the manifest does not otherwise carry.  A
    # graphics transition costs one boot, so gaps of a few minutes are normal; a
    # gap of hours means the machine was switched off, frozen or held at a firmware
    # prompt between items.  On 2026-12-11 a COSMIC box asked for a reboot at
    # 15:34:48 and did not boot again until Dec 14 09:59: the run resumed and
    # finished, so no abort note was written and every item after the gap was
    # measured on a machine that had sat unattended for three days.  Prefer the
    # `created` stamp each evidence entry carries - a bundle copied without
    # preserving mtimes would otherwise look like one long silence - and fall back
    # to mtimes for bundles that predate the field.
    stamps = []
    for row in rows:
        for entry in row.get("evidence", []):
            raw = entry.get("created")
            if not raw:
                continue
            try:
                seconds = datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            stamps.append((seconds, entry.get("path") or row.get("id") or "?"))
    if not stamps:
        stamps = [
            (os.path.getmtime(os.path.join(root, n)), os.path.relpath(os.path.join(root, n), bundle))
            for root, _, names in os.walk(items_dir) for n in names
        ]
    outage_note = os.path.join(bundle, "resume", "outage.txt")
    if len(stamps) > 1:
        stamps.sort()
        first, last = stamps[0][0], stamps[-1][0]
        gaps = sorted(((b[0] - a[0], a[1], b[1]) for a, b in zip(stamps, stamps[1:])), reverse=True)
        print(f"artifact span: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(first))}"
              f" .. {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(last))}"
              f" ({(last - first) / 3600.0:.2f} h)")
        for gap, before, after in gaps[:3]:
            if gap < MAX_EXPECTED_GAP_SECONDS:
                break
            where = f"{gap / 60:.0f} min of silence between {before} and {after}"
            if os.path.exists(outage_note):
                notes.append(f"{where} - recorded in resume/outage.txt")
            else:
                flags.append(f"{where} with nothing in the bundle explaining it: one "
                             "unusually slow item, or the machine being offline between "
                             "the two.  A boot costs minutes; `resume/outage.txt` is "
                             "written when the resume wrapper sees this gap.")

    thin = [(r.get("id"), len(r.get("evidence", []))) for r in rows if len(r.get("evidence", [])) <= 1]
    if thin:
        notes.append(f"{len(thin)} row(s) with a single piece of evidence: "
                     + ", ".join(f"{name}({n})" for name, n in thin))

    counts = collections.Counter(status.values())
    print()
    print(f"items: {len(os.listdir(items_dir))}  manifest rows: {len(rows)}  statuses: {dict(counts)}")
    print(f"evidence files named: {len(evidence)}  missing: {len(missing)}")
    for note in notes:
        print("NOTE:", note)
    print(f"flagged: {len(flags)}")
    for flag in flags:
        print("  FLAG:", flag)
    return 1 if flags else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("bundle", help="a run bundle directory (contains items/ and manifest.json)")
    return audit(parser.parse_args(argv[1:]).bundle)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
