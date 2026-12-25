"""Slider-shaped controls: where the handle is, and what moving it did.

COSMIC Settings has several controls whose state is a position rather than a name - the Panel and Dock
pages' size and opacity rows on 24.04 read on screen as `Small ——●—— Large` and `100 ————●`.  Nothing about
them is in an accessibility tree (there is none on COSMIC), and OCR reads the labels but never the handle,
so the handle has to come from pixels:

* the **fill** is the accent-coloured part of the groove, so its hue is measured from the row itself
  (`harness.gui.marks.dominant_accent`) rather than assumed - the accent is user-configurable, and the cyan
  in the screenshots is not a constant;
* the **handle** is a disc, so in the accent mask it is the column run whose vertical thickness spikes above
  the groove's thickness.  That spike works at both ends of the range, where a "rightmost accent pixel"
  heuristic does not: at 0 there is no fill at all, and at 100 the fill ends exactly where the handle is.

Everything here measures and reports; it never decides.  `read_track` answers "where is the handle now", and
`compare_tracks` answers "by how much did it move" - which is the only thing that can tell a working input
method from one that did nothing.  The caller picks the method (arrow keys, a click on the groove, a drag)
and stops at the first one whose **effect** is measured, the same rule the locator loop uses for clicks: two
wrong marks that both moved the right control scored 82 px and 27 px from the aim, so aim-accuracy is not
evidence and a moved handle is.
"""

from __future__ import annotations

from typing import Any, Sequence

from harness.gui.marks import dominant_accent, hue_of

__all__ = ["compare_tracks", "find_handle", "read_track"]

#: a column run this much thicker than the groove's median thickness is the handle, not the groove
HANDLE_THICKNESS_FACTOR = 1.8
#: and never thinner than this, so a 3 px anti-aliased groove cannot be a handle
MIN_HANDLE_THICKNESS = 8
#: nor narrower than this: on 10.17.90.120 the first slider read reported a "handle" 3 px wide and 24 px
#: tall at the band's right edge - that was the Settings window's accent **border**, a vertical line, which
#: is exactly the shape a disc is not.  A handle has to be about as wide as it is tall.
MIN_HANDLE_WIDTH = 6
#: the grey run a groove line may be, in pixels of vertical thickness
GROOVE_MIN_THICKNESS = 3
GROOVE_MAX_THICKNESS = 14
#: and how far from the band's own edges a peak may sit.  A control's accent outline is drawn on the panel
#: edge, so a peak touching the crop is treated as frame decoration, not as the control.
EDGE_EXCLUDE_PX = 4


def read_track(img, band: Sequence[int], *, accent: Sequence[int] | None = None) -> dict[str, Any]:
    """One slider row: the accent fill, the handle, and (when it can be seen) the grey groove.

    `band` is `[x, y, w, h]` in frame coordinates, tall enough to hold the groove and the handle.  The
    returned record is deliberately noisy - counts, thicknesses, both masks' extents - because a slider read
    that is wrong has to be diagnosable from the record, not guessed at from a screenshot.
    """
    import cv2
    import numpy as np

    x, y, width, height = (int(value) for value in band)
    crop = img[max(0, y):y + height, max(0, x):x + width]
    if crop.size == 0:
        return {"band": [x, y, width, height], "handle": None, "note": "empty band"}

    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    found_accent = accent
    if found_accent is None:
        measured = dominant_accent(img, band)
        if measured is None:
            return {"band": [x, y, width, height], "handle": None,
                    "note": "no saturated colour in this band: nothing is filled, so the handle cannot be "
                            "separated from the groove by colour here"}
        found_accent = measured["bgr"]
    target = hue_of(found_accent)

    saturation, value, hue = hsv[:, :, 1], hsv[:, :, 2], hsv[:, :, 0].astype(int)
    difference = np.abs(hue - target)
    accent_mask = ((saturation >= 80) & (value >= 80)
                   & (np.minimum(difference, 180 - difference) <= 12)).astype("uint8")
    # The unfilled groove: desaturated and mid-bright.  Optional - it only supplies the track's far end, so
    # a page that draws the groove another way loses the ratio and keeps the handle.
    groove_mask = ((saturation < 60) & (value >= 60) & (value <= 210)).astype("uint8")

    accent_columns = accent_mask.sum(axis=0)
    filled = np.flatnonzero(accent_columns > 0)
    record: dict[str, Any] = {"band": [x, y, width, height],
                              "accent": [int(c) for c in found_accent],
                              "accent_hue_bin": int(target)}
    if filled.size == 0:
        record["fill"] = None
    else:
        record["fill"] = [x + int(filled[0]), y, int(filled[-1] - filled[0] + 1), height]
        record["fill_thickness_median"] = int(np.median(accent_columns[filled]))

    # Handle = the widest accent columns.  Widths, not the mask's bounding box: a groove and its handle share
    # the same bounding box, and the handle is the only part that is thick.
    thickness = np.median(accent_columns[filled]) if filled.size else 0.0
    threshold = max(MIN_HANDLE_THICKNESS, HANDLE_THICKNESS_FACTOR * thickness)
    peaks = np.flatnonzero(accent_columns >= threshold)
    if peaks.size:
        # Drop runs that are really the window's accent border: tall and hairline, and touching the edge of
        # what was cropped.  Measured, not stylistic - the read this guard exists for found exactly that.
        candidates = []
        for column in range(len(accent_columns)):
            if accent_columns[column] < threshold:
                continue
            if column < EDGE_EXCLUDE_PX or column > len(accent_columns) - 1 - EDGE_EXCLUDE_PX:
                continue
            candidates.append(column)
        peaks = np.array(candidates, dtype=int) if candidates else np.array([], dtype=int)
    if peaks.size:
        # contiguous run of peak columns, taken around the strongest one
        strongest = int(max(peaks, key=lambda column: accent_columns[column]))
        start = strongest
        while start > 0 and accent_columns[start - 1] >= threshold:
            start -= 1
        stop = strongest
        while stop + 1 < len(accent_columns) and accent_columns[stop + 1] >= threshold:
            stop += 1
        handle_x = x + (start + stop) // 2
        handle_y = y + int(np.argmax(accent_mask[:, start:stop + 1].sum(axis=1)) if stop >= start else height // 2)
        width, height_px = int(stop - start + 1), int(accent_columns[strongest])
        if width < MIN_HANDLE_WIDTH:
            record["handle_rejected"] = {"x": handle_x, "width": width, "height": height_px,
                                         "why": f"narrower than {MIN_HANDLE_WIDTH} px: a hairline tall run "
                                                f"is an accent outline, not a handle"}
            record["handle"] = None
        else:
            record["handle"] = {"x": handle_x, "y": handle_y, "width": width, "height": height_px,
                                "how": "accent-thickness-spike"}
    elif filled.size:
        record["handle"] = {"x": x + int(filled[-1]), "y": y + height // 2, "width": MIN_HANDLE_WIDTH,
                            "height": int(accent_columns[filled[-1]]),
                            "how": "fill-end (no thickness spike: the groove may be all handle, or too thin)"}
    else:
        record["handle"] = None

    # A groove is a *thin line*, collinear with the accent fill.  Taking "any grey pixel in the band" was
    # wrong on 10.17.90.120: it spanned the whole row - x=2726..3392 - because the row's background is grey
    # too, and clicks aimed at "3% and 97% of the groove" landed on the words either side of the control and
    # did nothing at all.  So: keep only columns whose grey run is line-thin, in the rows the accent fill
    # itself occupies.
    fill_rows = np.flatnonzero(accent_mask.sum(axis=1) > 0)
    if fill_rows.size:
        band_top, band_bottom = max(0, int(fill_rows[0]) - 2), min(height, int(fill_rows[-1]) + 3)
        lines = groove_mask[band_top:band_bottom, :]
    else:
        lines = groove_mask
    line_counts = lines.sum(axis=0)
    line_columns = np.flatnonzero((line_counts >= GROOVE_MIN_THICKNESS)
                                  & (line_counts <= GROOVE_MAX_THICKNESS))
    if line_columns.size >= 40:
        first, last = _longest_run(line_columns)
        record["groove"] = [x + int(first), y, int(last - first + 1), height]
        record["groove_column_count"] = int(line_columns.size)
    else:
        record["groove"] = None
        record["groove_note"] = ("no line-thin grey run of at least 40 columns in the fill's own rows, so the "
                                 "track's ends are unknown and a ratio would be meaningless")

    handle = record.get("handle")
    groove = record.get("groove")
    fill = record.get("fill")
    # The track is the groove **plus** the fill, and this is where a wrong formula hid for a whole day.  The
    # groove mask is line-thin grey, and the filled part of the track is accent, not grey, so at a mid-range
    # value `groove` is only the stretch to the right of the handle: measured on 10.17.90.120 at the row's own
    # `45`, `fill [1153,713,119,24]` and `groove [1272,713,123,24]`, handle x 1261 - and the ratio that used
    # `(handle.x - groove.x) / groove.w` reported **0.0**, because the handle sits left of where the grey
    # starts.  At the far end the same formula produced (3848-3281)/11 = 51, clamped to 1.0, so it looked right
    # at both extremes and was wrong everywhere in between - the worst possible failure for a witness.
    if handle:
        left = min(value for value in [groove[0] if groove else None, fill[0] if fill else None]
                   if value is not None) if (groove or fill) else None
        right = max(value for value in ([groove[0] + groove[2] if groove else None,
                                         fill[0] + fill[2] if fill else None]) if value is not None) \
            if (groove or fill) else None
        if left is not None and right is not None and right > left:
            record["track"] = [left, y, right - left, height]
            record["ratio"] = round(max(0.0, min(1.0, (handle["x"] - left) / (right - left))), 3)
            record["ratio_note"] = ("measured across fill + groove: the groove mask is only the unfilled part "
                                    "of the track, so the groove alone is not the track")
    return record


def _longest_run(columns):
    """The longest consecutive stretch in a list of column indices."""
    if len(columns) == 0:
        return (0, 0)
    best_start = start = int(columns[0])
    previous, length, best_length = start, 1, 1
    for column in [int(value) for value in columns[1:]]:
        length = length + 1 if column == previous + 1 else 1
        start = start if length > 1 else column
        if length > best_length:
            best_length, best_start = length, start
        previous = column
    return best_start, best_start + best_length - 1


def compare_tracks(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """What the handle did between two reads of the same row.

    `moved` is the only thing that decides whether an input method worked.  `fill_px_delta` is reported
    beside it because a handle can move while the fill read stays the same (a groove drawn as one accent
    bar, a value pinned at 100), and a reviewer needs to see which of the two numbers carried the verdict.
    """
    left, right = before.get("handle"), after.get("handle")
    result: dict[str, Any] = {"moved": False, "dx": None, "dy": None}
    if left and right:
        result["dx"] = int(right["x"] - left["x"])
        result["dy"] = int(right["y"] - left["y"])
        result["moved"] = abs(result["dx"]) >= 4 or abs(result["dy"]) >= 4
    before_fill, after_fill = before.get("fill"), after.get("fill")
    if before_fill and after_fill:
        result["fill_px_delta"] = int(after_fill[2] - before_fill[2])
    for key in ("ratio", "handle", "fill", "groove", "note"):
        result[f"after_{key}"] = after.get(key)
    return result


def find_handle(track: dict[str, Any]) -> tuple[int, int] | None:
    """The handle's centre as an aim, or None when the row could not be read."""
    handle = track.get("handle")
    if not handle:
        return None
    return int(handle["x"]), int(handle["y"])
