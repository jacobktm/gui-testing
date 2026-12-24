"""The display arrangement: what the compositor says it is, and where the page's tiles are.

Two different measurements live here, and keeping them apart is the point.

**The arrangement itself** comes from the compositor, never from the screen: `cosmic-randr list`
prints each enabled output's `Position:`, and `cosmic-randr position <output> <x> <y>` sets it.  A
claim like "displays can be rearranged by dragging" (checklist item 17 of
<https://github.com/pop-os/cosmic-settings/blob/master/TESTING.md>) is therefore answerable by two
reads of state, and the arrangement can be put back exactly - which is what makes it safe to drag at
all.  Measured on 10.17.90.120 on 2026-12-24: dragging the tile the model picked at `[1184, 357]`
and releasing at `[925, 357]` took `HDMI-A-1 (0,0) / eDP-1 (1920,0)` to
`HDMI-A-1 (1920,0) / eDP-1 (0,0)`, and `set_positions` restored the original.

**Where to look for the tiles** comes from the page, and only decides the region: the Displays page
draws its pictures without naming them usefully.  OCR reads them as glyphs - `je)` at conf 46.0 and
`©` at conf 66.2 - and `eDP-1` is not drawn as text anywhere, so an aim keyed to output names can
only ever half-work.  What the page *does* draw is its instruction (`Drag to rearrange them`) and one
label row under the pictures (`23.1" HDMI-A-1 external display`, `18.0" laptop display`), and those
labels sit under the pictures they name.

Ink segmentation was tried here first and does not work: the band's ink is the arrangement **panel**,
a filled rounded rectangle, so every column inside it read as occupied (coarse profile
`0,0,0,0,0,0,0,90,88,89,90,90,90,90,100,100,100,100,96,100,0,0,0,0,0`) and the two pictures never
separated.  Words do separate them.

Nothing here decides which mark to act on.  That is the multimodal model's job, over an annotated
sheet, with the compositor's answer as the only stop condition.
"""
from __future__ import annotations

import subprocess
import time
from typing import Any, Sequence

from ..display.randr import cosmic_randr, enabled_outputs

#: OCR confidence that separates a label from a picture, measured on 2026-12-24: the tile pictures
#: read at conf 46.0 and 66.2, every word of the display labels at 91.1 or better.
LABEL_CONF = 80.0
#: how far apart two label words have to be to belong to different displays.  Measured: the widest
#: gap **inside** a label is 7 px (`23.1"` to `HDMI-A-1`), the gap **between** the two labels is
#: 159 px, so anything between those separates the columns without claiming where a tile's edge is.
CLUSTER_GAP_PX = 60


def positions() -> dict[str, tuple[int, int]]:
    """The arrangement as the compositor states it: output name -> Position."""
    return {output.name: tuple(output.position) for output in enabled_outputs(cosmic_randr())}


def set_positions(wanted: dict[str, tuple[int, int]], *, timeout: float = 20.0,
                  settle: float = 1.0, attempts: int = 2) -> dict[str, Any]:
    """Set the arrangement with the compositor's own command and re-read it.

    Returns `{"wanted": ..., "got": ..., "restored": bool, "calls": [...]}` rather than raising or
    printing, so the caller decides whether a failed restore is a warning or a failure - a test that
    leaves the desktop rearranged teaches the next run nothing, but it is not a product fault either.

    The per-call records exist because a silent restore failure is not hypothetical: on
    10.17.90.120 on 2026-12-24, after `tests/cosmic-settings/test_display_rearrange.py` passed both of
    its tests, the box was found holding `HDMI-A-1 (0,0) / eDP-1 (0,1080)` - a **vertical** layout,
    which is neither of the two horizontal states those tests move between, and the very next capture
    read `1920x2280`.  Every later GUI measurement on that box is wrong until this is fixed, so the
    two candidate causes are distinguished by evidence rather than guessed at: a `cosmic-randr
    position` call that failed (its stderr was previously discarded), or the arrangement editor
    applying the drag after the first re-read (hence the settle and the second attempt).
    """
    calls: list[dict[str, Any]] = []
    got: dict[str, tuple[int, int]] = {}
    for attempt in range(max(1, attempts)):
        for name, (x, y) in wanted.items():
            run = subprocess.run(["cosmic-randr", "position", name, str(x), str(y)],
                                 capture_output=True, text=True, timeout=timeout)
            calls.append({"attempt": attempt, "output": name, "wanted": [x, y],
                          "returncode": run.returncode, "stderr": run.stderr.strip()[:200]})
        time.sleep(settle)
        got = positions()
        if got == wanted:
            break
    return {"wanted": wanted, "got": got, "restored": got == wanted, "calls": calls}


def tile_slots(words: Sequence[Any]) -> tuple[list[int] | None, list[dict[str, Any]]]:
    """The arrangement area, and the columns its tiles occupy, measured off the page's words.

    Returns `(band, slots)` where `band` is an OpenCV region `[x, y, w, h]` for the model to work in
    and each slot carries the label cluster it was derived from, so a wrong guess is reviewable in the
    run record instead of silently aiming somewhere.

    Returns `(None, [])` when the page does not offer the two rows this is built from - which is a
    locator gap to report, never a statement about the control.
    """
    header = [word for word in words if word.word.strip().lower() in ("drag", "rearrange")]
    if header:
        y_top = max(word.box[1] + word.box[3] for word in header)
        x_lo = min(word.box[0] for word in header)
        x_hi = max(word.box[0] + word.box[2] for word in header)
    else:
        # Without the instruction sentence there is nothing to bound the area from above, and a band
        # guessed from the window would put marks over the whole page.
        return None, []
    below = [word for word in words if word.box[1] > y_top + 8]
    label_words = [word for word in below if word.conf >= LABEL_CONF]
    if not label_words:
        return None, []
    label_y = min(word.box[1] for word in label_words)
    row = sorted((word for word in label_words if abs(word.box[1] - label_y) <= 8),
                 key=lambda word: word.box[0])

    clusters: list[list[Any]] = []
    for word in row:
        previous_right = max(item.box[0] + item.box[2] for item in clusters[-1]) if clusters else None
        if not clusters or word.box[0] - previous_right > CLUSTER_GAP_PX:
            clusters.append([word])
        else:
            clusters[-1].append(word)

    band_left = min([x_lo] + [word.box[0] for word in row]) - 60
    band_right = max([x_hi] + [word.box[0] + word.box[2] for word in row]) + 60
    band = [int(band_left), int(y_top + 6), int(band_right - band_left), int(label_y - 6 - (y_top + 6))]
    slots = [{"x": int((min(word.box[0] for word in cluster)
                       + max(word.box[0] + word.box[2] for word in cluster)) / 2),
              "y": int(band[1] + band[3] / 2),
              "left": int(min(word.box[0] for word in cluster)),
              "right": int(max(word.box[0] + word.box[2] for word in cluster)),
              "words": [word.word for word in cluster]} for cluster in clusters]
    return band, slots


def drag_target(aim: Sequence[int], slots: Sequence[dict[str, Any]],
                extra_past_other_px: int = 20) -> tuple[int, int] | None:
    """Where to release a drag started at `aim`: past the middle of the other display's column.

    A release between two columns is ambiguous to an arrangement editor, so it has to be clearly on
    the far side of the other one - and kept inside the window, which a release past that column's
    **edge** would not be.
    """
    if len(slots) < 2:
        return None
    here = min(slots, key=lambda slot: abs(slot["x"] - aim[0]))
    other = max(slots, key=lambda slot: abs(slot["x"] - here["x"]))
    sign = 1 if other["x"] > aim[0] else -1
    return int(other["x"] + sign * extra_past_other_px), int(aim[1])
