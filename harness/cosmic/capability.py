"""Can this box run the COSMIC Settings suite at all, and what stops it.

A capability gap must be reported as a skip with a reason, never as a pass and never as a product
failure.  Measured inventory of the three lab boxes on 2026-12-21:

    10.17.90.167  Pop!_OS 22.04  GNOME/X11  no cosmic-settings, no cosmic-randr  -> cannot run
    10.17.90.120  Pop!_OS 24.04  COSMIC/Wayland, 2 outputs, scales 100% and 200% -> can run
    10.17.91.235  Pop!_OS 26.04  COSMIC/Wayland, 2 outputs, scales 100% and 150% -> can run

The hardware half cannot be installed: several Displays items need a second enabled output, and the
Bluetooth items need a paired device in range.  Those come out here as reasons, so a run on a
single-output laptop reports "cannot run" rather than fourteen green checks that clicked nothing.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any

from .state import settings_running
from ..display.randr import cosmic_randr, enabled_outputs
from ..gui.ocr import tesseract_available

__all__ = ["cosmic_capability", "cosmic_session_evidence"]

REQUIRED_COMMANDS = ("cosmic-settings", "cosmic-randr", "cosmic-screenshot", "dotool", "tesseract")


def cosmic_session_evidence(*, timeout: float = 8.0) -> dict[str, Any]:
    """Positive evidence that a COSMIC compositor is driving a session here.

    `XDG_CURRENT_DESKTOP` describes the environment the **caller** was started with, and a run driven
    over ssh has none.  Measured on the 24.04 box on 2026-12-25: every one of the 33 items of the
    COSMIC suite skipped with `desktop is '', not COSMIC`, one line after the same run's GUI preflight
    had captured a 3840x1200 frame and opened the panel menu (changed fraction 0.2147).  The desktop
    is not a thing a caller has to assert: `cosmic-comp` is the process that draws the session, and
    `cosmic-randr` only answers when it can talk to it, so both are asked here.  `pgrep -x`, for the
    reason recorded in `.state.settings_running` - `-f` matches the harness's own ssh command line.
    """
    evidence: dict[str, Any] = {"compositor_running": False, "pids": []}
    try:
        done = subprocess.run(["pgrep", "-x", "cosmic-comp"], capture_output=True, text=True,
                              timeout=timeout)
        pids = done.stdout.split()
        evidence["pids"] = pids[:4]
        evidence["compositor_running"] = done.returncode == 0 and bool(pids)
    except (OSError, subprocess.SubprocessError) as exc:
        evidence["pgrep_error"] = str(exc)
    return evidence


def cosmic_capability() -> dict[str, Any]:
    """A report, not an exception: the caller turns `ok: False` into a skip with `reason`."""
    problems: list[str] = []
    report: dict[str, Any] = {"ok": False, "reason": "", "problems": problems, "checks": {}}

    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    evidence = cosmic_session_evidence()
    report["checks"]["desktop"] = desktop
    report["checks"]["cosmic_session"] = evidence
    if "COSMIC" not in desktop.upper() and not evidence["compositor_running"]:
        # Both ways of knowing are missing.  Either one is enough: the env var is what the desktop
        # itself set, the process is what a headless caller can measure, and the 2026-12-25 24.04 run
        # had the second and not the first while its desktop was demonstrably working.
        problems.append(f"desktop is {desktop!r} and no cosmic-comp process is running")

    from ..display.wayland import ensure_wayland_display

    wayland, note = ensure_wayland_display()
    report["checks"]["wayland"] = {"display": wayland, "note": note}
    if not wayland:
        problems.append("no Wayland compositor reachable (WAYLAND_DISPLAY unresolved)")

    missing = [name for name in REQUIRED_COMMANDS if not shutil.which(name)]
    report["checks"]["commands"] = {name: shutil.which(name) for name in REQUIRED_COMMANDS}
    if missing:
        problems.append("missing commands: " + ", ".join(missing))

    outputs = enabled_outputs(cosmic_randr())
    report["checks"]["outputs"] = [{"name": out.name, "scale": out.scale,
                                    "logical": list(out.logical), "position": list(out.position)}
                                   for out in outputs]
    if not outputs:
        problems.append("cosmic-randr reports no enabled output")

    ocr = tesseract_available()
    report["checks"]["ocr"] = ocr
    if not ocr["ok"]:
        problems.append("OCR unusable: " + "; ".join(ocr["problems"]))

    dotool = shutil.which("dotool")
    report["checks"]["dotool_binary"] = bool(dotool)
    if not dotool:
        problems.append("dotool is not installed")

    report["settings_running"] = settings_running()
    report["second_output_available"] = len(outputs) > 1
    report["ok"] = not problems
    report["reason"] = "; ".join(problems)
    return report
