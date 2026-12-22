"""Out-of-band witnesses for COSMIC Settings: what the system says, not what the screen looks like.

A checklist item that ends with "the frame changed" proves only that the harness can click.  Every
item in this suite therefore records the system's own answer before and after, in this order of trust:

1. **A witness command** — `system76-power profile`, `timedatectl show -p Timezone --value`,
   `wpctl get-volume`, `cosmic-randr list`, `hostnamectl`.  This is what the verdict is asserted on.
2. **The config diff** — COSMIC stores one file per key under `~/.config/cosmic` and
   `~/.local/state/cosmic`, and writes it only once a value differs from the default.  Diffing that
   tree is how a control's key gets *found*, which is the precondition for writing the next, tighter
   test for that control.  Measured inventory (24.04 box, 2026-12-21): only 8 keys existed before
   anything was touched, and the power-mode control writes **no key at all** — its state lives in the
   daemon — which is exactly the kind of fact a screenshot can never tell you.
3. **`active_page`** — `~/.local/state/cosmic/com.system76.CosmicSettings/v1/active_page` holds the
   page the window believes it is showing.  Measured ids are not the sidebar labels (`display`, not
   `Displays`; `network-and-wireless`, not `Network & wireless`), so navigation is witnessed by this
   file and never by reading the picture back.
4. The frame diff, recorded last and never alone.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any, Sequence

__all__ = [
    "CONFIG_ROOT",
    "STATE_ROOT",
    "ACTIVE_PAGE",
    "PAGE_IDS",
    "active_page",
    "settings_running",
    "snapshot_config",
    "diff_config",
    "config_key_exists",
    "read_config_value",
    "run_witness",
    "run_witnesses",
    "witness_changes",
]

CONFIG_ROOT = Path("~/.config/cosmic").expanduser()
STATE_ROOT = Path("~/.local/state/cosmic").expanduser()
ACTIVE_PAGE = STATE_ROOT / "com.system76.CosmicSettings/v1/active_page"

#: sidebar label -> the id `active_page` actually stores.  Measured by clicking each page and reading
#: the file (runs/nav3: power -> sound -> network-and-wireless -> display -> time), because the ids
#: are not the labels and a test that assumes they are will assert on a guess.
PAGE_IDS = {
    "network": "network-and-wireless",
    "bluetooth": "bluetooth",
    "accessibility": "accessibility",
    "desktop": "desktop",
    "displays": "display",
    "sound": "sound",
    "power": "power",
    "input": "input-devices",
    "applications": "applications",
    "time": "time",
    "system": "system",
    "about": "system",
}


def active_page() -> str | None:
    """The page COSMIC Settings believes it is showing, or None if it is not stored.

    The file is a JSON string, quotes included, so it is parsed rather than read as text.
    """
    try:
        return json.loads(ACTIVE_PAGE.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None


def settings_running(*, timeout: float = 5.0) -> bool:
    """Whether a COSMIC Settings process is alive.

    `pgrep -x`, not `pgrep -f`: matching the full command line matched the harness's own ssh command
    line, which made a dead window look alive and a liveness witness useless.
    """
    done = subprocess.run(["pgrep", "-x", "cosmic-settings"], capture_output=True, text=True,
                          timeout=timeout)
    return done.returncode == 0


def snapshot_config(root: Path | str = CONFIG_ROOT) -> dict[str, list[Any]]:
    """Size and content hash of every file under a config root, keyed by relative path.

    Cheap and complete: the whole tree measured 8 files on a fresh box.  Hashing rather than storing
    the text keeps the evidence small and still detects a rewrite that changes nothing visible.
    """
    base = Path(root).expanduser()
    state: dict[str, list[Any]] = {}
    if not base.is_dir():
        return state
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        state[str(path.relative_to(base))] = [len(data), hashlib.sha1(data).hexdigest()[:12]]
    return state


def config_key_exists(root: Path | str, key: str) -> bool:
    """Whether one named config key exists, for tests that assert on a key by name."""
    return (Path(root).expanduser() / key).is_file()


def read_config_value(root: Path | str, key: str) -> str | None:
    """The stored value of one config key, or None when the key does not exist.

    COSMIC stores one file per key, so the file's text *is* the value: `is_dark` reads `true`, the
    wallpaper key reads a list of per-output paths.  Asserting on the value rather than only on the
    key changing is what lets a test tell "the switch wrote something" from "the switch wrote `true`",
    and it is how item 9's "does not affect other aspects of the theme" becomes a comparison of two
    stored values instead of a screenshot.
    """
    path = Path(root).expanduser() / key
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def diff_config(before: dict[str, Sequence[Any]], after: dict[str, Sequence[Any]]) -> dict:
    """What a control wrote.  `appeared` is the common case, because defaults are not stored."""
    return {
        "appeared": sorted(key for key in after if key not in before),
        "changed": sorted(key for key in after if key in before and after[key] != before[key]),
        "gone": sorted(key for key in before if key not in after),
    }


def run_witness(command: str, *, timeout: float = 60.0) -> dict[str, Any]:
    """Run one witness command and record its answer.

    `shell=True` because the witnesses people write are pipelines (`pactl list sinks | grep -c ...`),
    and every one of them is recorded verbatim so a reviewer can re-run it.  These are read-only
    queries by construction: a witness that changes state is an action and belongs in the workflow.
    """
    done = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=timeout)
    return {
        "command": command,
        "returncode": done.returncode,
        "stdout": (done.stdout or "").strip(),
        "stderr": (done.stderr or "").strip(),
        "answer": " ".join(((done.stdout or "") + " " + (done.stderr or "")).split())[:200],
    }


def run_witnesses(commands: Sequence[str], *, timeout: float = 60.0) -> dict[str, dict[str, Any]]:
    """Several witnesses at once, keyed by command text."""
    return {command: run_witness(command, timeout=timeout) for command in commands}


def witness_changes(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> dict:
    """Which witnesses moved, and how.

    The `moved` list is the usual verdict for a "does this control do anything" item; an empty list
    means either the control is broken or the wrong witness was chosen, and the report shows both
    sides so the reader can tell which.
    """
    moved, unchanged = [], []
    for command, record in before.items():
        other = after.get(command, {})
        if record.get("answer") != other.get("answer"):
            moved.append({"command": command, "before": record.get("answer"),
                          "after": other.get("answer")})
        else:
            unchanged.append({"command": command, "answer": record.get("answer")})
    return {"moved": moved, "unchanged": unchanged,
            "any": bool(moved), "note": "an unchanged witness is a finding, not a formatting detail"}
