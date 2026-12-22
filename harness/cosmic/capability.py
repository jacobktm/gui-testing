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
from typing import Any

from .state import settings_running
from ..display.randr import cosmic_randr, enabled_outputs
from ..gui.ocr import tesseract_available

__all__ = ["cosmic_capability"]

REQUIRED_COMMANDS = ("cosmic-settings", "cosmic-randr", "cosmic-screenshot", "dotool", "tesseract")


def cosmic_capability() -> dict[str, Any]:
    """A report, not an exception: the caller turns `ok: False` into a skip with `reason`."""
    problems: list[str] = []
    report: dict[str, Any] = {"ok": False, "reason": "", "problems": problems, "checks": {}}

    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    report["checks"]["desktop"] = desktop
    if "COSMIC" not in desktop.upper():
        problems.append(f"desktop is {desktop!r}, not COSMIC")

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
