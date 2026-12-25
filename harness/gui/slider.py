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
#: how long the longest line-thin grey run has to be before it is called a groove.  The count of such columns
#: is not enough: scattered specks add up while describing nothing, and a 3 px speck used as a track's end
#: turned a 220 px slider into a 587 px one (Sound page's input row, 24.04, 2026-12-25).
MIN_GROOVE_RUN = 40
#: how far apart two pieces of the track may sit and still be one track.  A slider's fill and its unfilled
#: remainder touch, so the real gap tolerance is small; what it has to reject is a piece from somewhere else
#: on the row.
TRACK_JOIN_GAP = 24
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
    first, last = _longest_run(line_columns)
    run = int(last - first + 1)
    if run >= MIN_GROOVE_RUN:
        record["groove"] = [x + int(first), y, run, height]
        record["groove_column_count"] = int(line_columns.size)
    else:
        # A *count* of line-thin columns is not a groove.  Measured on the Sound page's input row (24.04, run
        # 20261225T012936Z-4e87c3): 40+ scattered grey columns whose **longest run was 3 px**, reported as
        # `groove [818,547,3,24]` - a speck 367 px left of the fill's own left edge at 1185.  Taken as the
        # track's left end it turned a 220 px slider into a 587 px one, and every press aimed with it landed in
        # the wrong place: the aim for `80` was x 1287, which is 46% of the control's real track.
        record["groove"] = None
        record["groove_note"] = (f"the longest line-thin grey run is {run} column(s), under the "
                                 f"{MIN_GROOVE_RUN} a groove has to be: what is there is specks, not a track")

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
    # Joining the two pieces has one rule: they have to be **next to each other**.  The Sound page's input row
    # showed why that is not free - `groove [818,547,3,24]` and `fill [1185,547,220,24]` are not one track's two
    # halves, and unioning them described a 587 px control that does not exist, so a press aimed at `80` landed
    # on 48 (x 1287 is 46% of the control's real 220 px track).
    # Each piece carries its **kind**, because that decides whether a ratio from it means anything.
    pieces: list[tuple[str, list[int]]] = []
    if fill:
        pieces.append(("fill", fill))
    if groove:
        pieces.append(("groove", groove))
    if pieces:
        pieces.sort(key=lambda item: item[1][0])
        clusters = [[pieces[0]]]
        for kind, piece in pieces[1:]:
            end = max(item[1][0] + item[1][2] for item in clusters[-1])
            if piece[0] - end <= TRACK_JOIN_GAP:
                clusters[-1].append((kind, piece))
            else:
                clusters.append([(kind, piece)])
        spans = [(min(item[1][0] for item in cluster), max(item[1][0] + item[1][2] for item in cluster))
                 for cluster in clusters]
        chosen = 0
        if handle and len(spans) > 1:
            inside = [index for index, (span_left, span_right) in enumerate(spans)
                      if span_left <= handle["x"] <= span_right]
            chosen = inside[0] if inside else min(range(len(spans)),
                                                  key=lambda index: abs(handle["x"] - sum(spans[index]) // 2))
            record["track_pieces"] = [list(span) for span in spans]
            # Computed before the f-string: an f-string cannot carry a comprehension split across two adjacent
            # literals, and the first version of this line was a SyntaxError that stopped the import of
            # `harness.gui.slider` - which took the probes and the whole cosmic-settings suite down with it
            # (measured on 10.17.90.120 minutes later, when a deploy of that file made every run fail at
            # conftest import with `f-string: expecting '}'`).
            others = [list(span) for index, span in enumerate(spans) if index != chosen]
            record["track_note"] = (f"{len(spans)} separate pieces on this row, so the one holding the handle "
                                    f"is the track and {others} are not")
        left, right = spans[chosen]
        if right > left:
            record["track"] = [left, y, right - left, height]
            # `track_complete` is the flag a caller needs before it spends an actuation: **both ends of the
            # control have been seen** only when the groove is part of the chosen span.  It is recorded for the
            # press tier of `set_slider_value`, which aims at `left + fraction * width` and would press at a
            # nonsense x on a span that is only the filled part of a track.
            kinds = {kind for kind, _ in clusters[chosen]}
            record["track_complete"] = "groove" in kinds
            if handle:
                if "groove" in kinds:
                    record["ratio"] = round(max(0.0, min(1.0, (handle["x"] - left) / (right - left))), 3)
                    record["ratio_note"] = ("measured across the joined fill + groove: the groove mask is only "
                                            "the unfilled part of the track, so the groove alone is not the "
                                            "track, and the fill alone is not either")
                else:
                    # A track made of **fill only** has no meaningful ratio: the fill's right end is the handle,
                    # so the handle sits at 1.0 whether the row reads 5 or 95.  That is the same failure shape as
                    # the old groove-only divisor - right at an extreme, wrong everywhere between - so the honest
                    # answer is no number rather than a confident wrong one.  The value still has a witness: the
                    # number printed on the row.
                    record["ratio_note"] = ("no ratio: this track is the accent fill alone, whose right end is "
                                            "the handle itself, so it would read 1.0 at any value; the unfilled "
                                            "remainder of the track was not found")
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
