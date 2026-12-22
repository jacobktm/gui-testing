"""Frame differencing: what a click actually changed, and where.

The harness has no window-management API on COSMIC — there is no `wmctrl`, and the compositor exposes
nothing the harness can query — so "the settings window is the region this launch changed" and "this
click repainted that row" are both answered the same way: subtract two frames.  Measured, on the
24.04 box:

* launching COSMIC Settings changed 1.4M pixels concentrated in one box; that box *is* the window,
  and it is measured rather than assumed from a window tool that does not exist here.
* clicking the *High performance* radio changed **416 px** — at the *Balanced* ring, the previously
  selected sibling, not at the control that was clicked (runs/ctl2).  A check that only asks "did
  pixels change at the aim point" fails on every radio in COSMIC.
* a click that lands on a section heading changes ~116 px (a hover highlight) and changes no state,
  which is how the heading/row confusion in runs/ctl1 shows up in the numbers.

Both thresholds below come from those measurements: `threshold=40` per-pixel sum-of-abs-channels
separates a repaint from a clock ticking in the panel, and a change under ~20000 px after closing a
window is "back to baseline".
"""
from __future__ import annotations

from typing import Sequence

__all__ = ["changed", "contains", "overlaps", "union_box"]


def changed(before, after, *, threshold: int = 40,
            limit: int = 6) -> tuple[int, list[list[int]]]:
    """Changed pixels and the boxes that changed, largest first.

    Frames of different sizes return `(0, [])` rather than raising: a mode change between two
    captures is a real thing that happens (the Displays items change modes), and the caller has to
    be able to see "not comparable" without unwinding an exception.
    """
    import cv2
    import numpy as np

    if before is None or after is None or before.shape != after.shape:
        return 0, []
    mask = (np.abs(after.astype(int) - before.astype(int)).sum(axis=2) > threshold).astype("uint8")
    boxes = [cv2.boundingRect(contour)
             for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]]
    boxes.sort(key=lambda box: -(box[2] * box[3]))
    return int(mask.sum()), [[int(value) for value in box] for box in boxes[:limit]]


def contains(box: Sequence[int], x: int, y: int) -> bool:
    """Whether a point is inside a box.  Boxes are `[x, y, w, h]`, as OpenCV reports them."""
    return box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]


def overlaps(a: Sequence[int], b: Sequence[int]) -> bool:
    """Whether two boxes overlap."""
    return not (a[0] + a[2] < b[0] or b[0] + b[2] < a[0]
                or a[1] + a[3] < b[1] or b[1] + b[3] < a[1])


def union_box(boxes: Sequence[Sequence[int]]) -> list[int] | None:
    """The box around several boxes, or None for no boxes.

    Used to widen a word box into the region a click should have changed: a control's indicator, its
    label and its repaint are three separate contours.
    """
    if not boxes:
        return None
    left = min(box[0] for box in boxes)
    top = min(box[1] for box in boxes)
    right = max(box[0] + box[2] for box in boxes)
    bottom = max(box[1] + box[3] for box in boxes)
    return [left, top, right - left, bottom - top]
