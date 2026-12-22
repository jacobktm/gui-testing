"""Where a COSMIC Settings control actually is, given where its words are.

Three measurements, all made on the 24.04 box and all of them contradicting the obvious guess:

1. **A control's indicator sits left of its label.**  The `Balanced` word was at x~2790 while the
   radio ring that visibly changed was at x 2720..2736 (runs/ctl3).  Comparing a repaint with the word
   box alone reports "nothing changed at that control" for every radio, checkbox and switch.
   `row_band()` widens a word box by four line-heights to the left and half a line-height up and down.
2. **A section heading is not a row.**  The bold `Keyboard shortcuts` heading is a label, and the row
   is `View and customize shortcuts`; clicking the heading produced a 116 px hover highlight and no
   state change.  Nothing here claims to classify headings from geometry — on one measured pair, the
   heading and the row differ only in text — so the check is on the **effect**: `looks_like_hover()`
   reports the hover signature and the witness decides.
3. **Aim at the middle of the row, not the first word.**  Rows are laid out with their label left and
   their indicator right; the middle of the row band is the point that is inside the row for every
   control kind measured (radio, switch, button).

Nothing here caches the window or the layout: the Displays items change both by dragging and by
changing modes, so geometry is re-read on every call.
"""
from __future__ import annotations

from typing import Any, Sequence

from ..gui.framediff import changed, contains, overlaps

__all__ = ["content_box", "row_band", "control_aim", "looks_like_hover", "effect_summary",
           "HOVER_MAX_PIXELS"]

#: a change under this many pixels is a hover highlight, not an effect.  Measured: a heading click
#: changed 116 px; a radio repaint changed 416 px; a switch changed ~736 px of accent bar.
HOVER_MAX_PIXELS = 200

#: fraction of a settings window's width taken by the sidebar.  Measured from the window the launch
#: changed: the sidebar's right edge sat at 0.24 of the window width on both COSMIC boxes.
SIDEBAR_FRACTION = 0.24

#: the window's header band, in pixels: the title and the back/quit buttons above the page content.
HEADER_BAND = 70


def content_box(window: Sequence[int]) -> list[int]:
    """The page's content area: the window minus the sidebar and the header band.

    Reading words from this box instead of the whole frame is what stops a page read picking up the
    wallpaper or the sidebar, both of which produced candidate matches in runs/ctl1.  A content box
    that does not end at the window's right edge reads wallpaper to the right of the window, and that
    is how a probe found words that were not in the window at all.
    """
    x, y, width, height = (int(value) for value in window)
    sidebar = int(SIDEBAR_FRACTION * width)
    return [x + sidebar, y + HEADER_BAND, width - sidebar, max(60, height - HEADER_BAND)]


def crop_box(frame, box: Sequence[int]):
    """Crop a frame to [x, y, width, height], clamped to the frame.

    Boxes in this harness come from measurements that can be a pixel or two off the frame's edge - a
    maximized window reported at the full output size, an output at the right of a multi-monitor frame -
    and numpy turns a slice that runs past the end into an empty array, which then fails somewhere far
    away as a shape error or an all-black OCR read.  So the clamp happens here, once, and a box that is
    entirely outside the frame returns None rather than an empty crop.
    """
    if frame is None or len(box) != 4:
        return None
    x, y, width, height = (int(value) for value in box)
    frame_height, frame_width = frame.shape[:2]
    left, top = max(0, x), max(0, y)
    right, bottom = min(frame_width, x + width), min(frame_height, y + height)
    if right - left < 1 or bottom - top < 1:
        return None
    return frame[top:bottom, left:right]


def row_band(box: Sequence[int], indicator: int = 4) -> list[int]:
    """A control's row, widened for the indicator that sits before its label.

    `indicator` is in line-heights: four to the left covers the 70 px gap measured between the
    `Balanced` word and its radio ring at this UI scale.
    """
    x, y, width, height = (int(value) for value in box)
    return [x - indicator * height, y - height // 2, width + indicator * height, height * 2]


def control_aim(box: Sequence[int]) -> tuple[int, int]:
    """The point to click for a control whose words are in `box`: the row's horizontal middle."""
    x, y, width, height = (int(value) for value in box)
    return (x + width // 2, y + height // 2)


def looks_like_hover(effect: dict[str, Any]) -> bool:
    """Whether a click's only effect was a hover highlight.

    Measured on Input devices > Keyboard shortcuts: clicking the bold `Keyboard shortcuts` **heading**
    (which is a label, not a control - the row is `View and customize shortcuts`) changed 116 px and
    no state.  A click that changes under ~200 px with no witness movement is the signature of aiming
    at a heading, a divider or a scroll area, and the workflow says so instead of reporting a step
    that appears to have worked.
    """
    pixels = effect.get("changed_pixels", 0)
    return 0 < pixels < HOVER_MAX_PIXELS and not effect.get("changed_at_other_control")


def effect_summary(before, after, aim: Sequence[int],
                   group_boxes: Sequence[tuple[str, Sequence[int]]] = ()) -> dict[str, Any]:
    """Where a click's change appeared, and whether that is the kind of change to expect.

    For a radio group the visible repaint is at the control that was **previously** selected (416 px
    at the `Balanced` ring when `High performance` was clicked), so `changed_at_aim: false` is not
    evidence of a missed click.  The witness commands decide the verdict; this records what the pixels
    did so that a reviewer can see the repaint and its location.
    """
    total, boxes = changed(before, after)
    at_aim = [box for box in boxes if contains(box, int(aim[0]), int(aim[1]))]
    at_other = []
    for label, box in group_boxes:
        if not box:
            continue
        band = row_band(box)
        if any(overlaps(band, change) for change in boxes):
            at_other.append(label)
    return {"changed_pixels": total, "boxes": boxes[:4], "changed_at_aim": bool(at_aim),
            "changed_at_other_control": at_other,
            "note": "for radio groups the repaint is at the previously selected control; the "
                    "witness commands are the verdict"}
