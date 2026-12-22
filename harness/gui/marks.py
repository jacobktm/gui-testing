"""Reading selection state from the marks COSMIC draws, in whatever accent the user chose.

COSMIC publishes no accessibility tree on these boxes — measured 2026-12-21: zero AT-SPI bus names,
`at-spi-dbus-bus.service` inactive — so "is this option selected" and "is this switch on" have to be
answered from the frame.  The marks are unambiguous once the accent is known:

    Input devices > Touchpad, 24.04 box, runs/issue1573
        selected radio     solid disc,  16x16 box, 176 accent pixels
        unselected radio   no accent at all (grey outline)
        switch on          accent bar,  48x24 box, 720 accent pixels

**The accent is a user setting**, so no colour may be hard-coded: Desktop > Appearance changes it,
and pop-os/cosmic-settings issue 2357 is about it resetting.  A witness pinned to COSMIC's default
cyan reports "nothing is selected" for a page that is drawing perfectly — a silent false negative on
every switch and radio item.  So this module either derives the accent from the frame or takes it as
a parameter, and always records which of the two happened:

* `dominant_accent()` — the modal saturated hue inside a UI box.  Every selected control draws in the
  accent, so that colour *is* the accent in use, whatever the theme.  Restricted to a box because the
  wallpaper is full of saturated colour and would win the histogram.
* `accent_from_config()` — what the user configured, when a config file says so.  Measured on the
  24.04 box: **no accent or theme key exists** under `~/.config/cosmic` at all, so the honest answer
  on a default box is `stored: false`, meaning "the default theme is in effect", not "unknowable".

Matching is by **hue, not colour distance**: COSMIC draws switches with a gradient, so the pixels of
one switch are not one RGB value, and a colour-distance tolerance tuned on a cyan theme clips bars
on another theme.  Hue is what a theme changes and what a gradient preserves.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Sequence

__all__ = [
    "accent_from_config",
    "dominant_accent",
    "hue_of",
    "accent_marks",
    "describe_accent",
]

#: config file-name fragments that could hold an accent choice.  None existed at inventory time on
#: either box, so a hit is reported as a discovery, and a miss is `stored: false`.
ACCENT_KEY_HINTS = ("accent", "theme_accent", "accent_color")


def accent_from_config(roots: Iterable[str] = ("~/.config/cosmic",
                                               "~/.local/state/cosmic")) -> dict[str, Any]:
    """The accent the user configured, if any config file says so.

    COSMIC stores one file per key and writes it only when it differs from the default, so
    `stored: false` means the default theme is in effect.  Callers then fall back to
    `dominant_accent()` and say in the evidence that they did.
    """
    searched: list[str] = []
    found: list[dict[str, str]] = []
    for root in roots:
        base = Path(root).expanduser()
        searched.append(str(base))
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            name = path.name.lower()
            if any(hint in name for hint in ACCENT_KEY_HINTS):
                try:
                    raw = path.read_text(encoding="utf-8", errors="replace")[:120]
                except OSError as error:
                    raw = f"unreadable: {error}"
                found.append({"file": str(path), "value": raw.strip()})
    return {"stored": bool(found), "matches": found, "roots_searched": sorted(set(searched))}


def dominant_accent(img, box: Sequence[int], *, min_saturation: int = 90,
                    min_value: int = 90) -> dict[str, Any] | None:
    """The accent colour in use inside `box`, derived from pixels, or None if there is none.

    None is a real answer and must be handled: a grey or white accent, or a page with nothing
    selected, both produce it, and in either case selection state cannot be judged from pixels.
    """
    import cv2
    import numpy as np

    x, y, width, height = (int(value) for value in box)
    crop = img[max(0, y):y + height, max(0, x):x + width]
    if crop.size == 0:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    paint = (hsv[:, :, 1] >= min_saturation) & (hsv[:, :, 2] >= min_value)
    if int(paint.sum()) < 20:
        return None
    hues = hsv[:, :, 0][paint]
    # OpenCV hue is 0..179; 2-degree bins keep neighbouring accents distinct without splitting one.
    counts = np.bincount(hues, minlength=180)
    modal = int(np.argmax(counts))
    near = np.abs(hues.astype(int) - modal) <= 3
    pixels = crop.reshape(-1, 3)[paint.reshape(-1)][near]
    if len(pixels) == 0:
        return None
    blue, green, red = (int(value) for value in pixels.mean(axis=0))
    return {"bgr": [blue, green, red], "hue_bin": modal,
            "pixels": int((hues == modal).sum()),
            "share_of_box": round(float(paint.sum()) / (crop.shape[0] * crop.shape[1]), 4)}


def hue_of(bgr: Sequence[int]) -> int:
    """OpenCV's hue (0..179) for a BGR colour."""
    import cv2
    import numpy as np

    pixel = np.array([[[int(value) for value in bgr]]], dtype="uint8")
    return int(cv2.cvtColor(pixel, cv2.COLOR_BGR2HSV)[0][0][0])


def accent_marks(img, box: Sequence[int], *, accent: Sequence[int] | None = None,
                 min_area: int = 30, hue_slack: int = 5) -> dict[str, Any]:
    """Every accent-coloured mark in a UI box, classified by shape, in frame coordinates.

    Shapes are the measured sizes above: a disc is a near-square blob at least 55% filled and at
    least 60 px (a selected radio), a toggle is a bar at least 1.6x wider than tall (an on switch).
    Everything else is reported under `other` rather than discarded, because a new control kind is
    evidence, not noise.

    `accent` should be given when the check has established it — from `accent_from_config()` when a
    key exists, otherwise from the frame of a page known to show a selected control.  Left out, this
    derives it from `box` itself, which is only valid when that box contains at least one selected
    control; the returned record says which happened (`accent_derived_from_frame`) so a reviewer can
    see what the verdict assumed.
    """
    import cv2
    import numpy as np

    x, y, width, height = (int(value) for value in box)
    crop = img[max(0, y):y + height, max(0, x):x + width]
    if crop.size == 0:
        return {"accent": None, "discs": [], "toggles": [], "other": [], "note": "empty box"}
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    paint = (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 90)
    derived = accent is None
    if accent is None:
        found = dominant_accent(img, box)
        if found is None:
            return {"accent": None, "discs": [], "toggles": [], "other": [],
                    "note": "no saturated colour in this box: the accent is grey or nothing is "
                            "selected, and selection state cannot be judged from pixels here"}
        target, accent = found["hue_bin"], found["bgr"]
    else:
        target = hue_of(accent)
    difference = np.abs(hsv[:, :, 0].astype(int) - target)
    mask = (paint & (np.minimum(difference, 180 - difference) <= hue_slack)).astype("uint8")
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, 8)
    marks: dict[str, Any] = {"accent": list(accent), "accent_hue_bin": target,
                             "accent_derived_from_frame": derived, "discs": [], "toggles": [],
                             "other": []}
    for index in range(1, count):
        left, top, comp_w, comp_h, area = (int(value) for value in stats[index])
        if area < min_area:
            continue
        mark = {"box": [x + left, y + top, comp_w, comp_h], "area": area,
                "fill": round(area / float(comp_w * comp_h), 3)}
        fill = area / float(comp_w * comp_h)
        if comp_w <= 24 and comp_h <= 24 and abs(comp_w - comp_h) <= 4 and fill >= 0.55 and area >= 60:
            marks["discs"].append(mark)
        elif comp_w >= 1.6 * comp_h and comp_w <= 120:
            marks["toggles"].append(mark)
        else:
            marks["other"].append(mark)
    for kind in ("discs", "toggles", "other"):
        marks[kind].sort(key=lambda mark: (mark["box"][1], mark["box"][0]))
    return marks


def describe_accent(answer: dict[str, Any]) -> str:
    """One line for the log and the report, so the evidence states what a check assumed."""
    if answer.get("accent") is None:
        return f"accent: {answer.get('note', 'undeterminable from this frame')}"
    blue, green, red = answer["accent"]
    source = "derived from this frame" if answer.get("accent_derived_from_frame") else "given"
    return (f"accent: rgb({red},{green},{blue}) hue bin {answer.get('accent_hue_bin')} ({source})")
