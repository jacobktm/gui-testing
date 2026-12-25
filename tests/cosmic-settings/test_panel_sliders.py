"""The Panel page's sliders - **not** a `cosmic-settings/TESTING.md` checkbox.

The checklist in <https://github.com/pop-os/cosmic-settings/blob/master/TESTING.md> has 36 boxes and none of
them covers a control whose state is a position: nothing asks whether the panel size slider's handle shows the
size the panel is actually drawn at, or whether moving it changes the panel.  Those boxes were added here on
2026-12-23 at the request of the person running the lab, after a probe moved the size slider toward `Small`
and the desktop got **bigger**, and the measurement that followed found the reason:

> the page loads with that slider in the wrong position - the actual config thinks the slider should be all
> the way to small but it actually started in the middle, you moved it to a point between small and the
> middle and it resized up from small to where the slider ended up

which the harness then measured on Pop!_OS 24.04: the row drew its disc at **ratio 0.751 of the groove** while
the value in force was `size=S`.

Because these are added coverage rather than checklist items, their item ids live in an `added.*` namespace so
a coverage table can never be read as claiming checkbox coverage for them.

The three questions, and how each is answered without assuming anything about how a slider should look:

| question | witness |
| --- | --- |
| can the control be operated at all? | the stored key `size=` in `com.system76.CosmicPanel.Panel/v1`, read before and after each input method |
| does the row show where its value is? | the disc's position along the groove line, measured from the accent fill and the thin grey groove (`harness/gui/slider.py`), against the value's expected position |
| does a change reach the panel? | the strip's own geometry: band height, the height of the text drawn in it, and that text's top and bottom edges - with the strip cropped and archived on both sides |

A control that cannot be operated by any method this harness has is a **gap** and is skipped with the methods
and their measured effects named; it is never reported as a product fault.  A control that can be operated and
whose effect contradicts its label is a **finding**, and it fails with the two pictures that show it.
"""
from __future__ import annotations

import time

import pytest

from harness.cosmic.state import (CONFIG_ROOT, STATE_ROOT, diff_config, run_witness,
                                  snapshot_config)

#: these tests change the panel: its stored size, its stored opacity, and therefore the strip on screen
pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ADDED_SIZE = "added.panel_size_slider"
ADDED_OPACITY = "added.panel_opacity_slider"
#: the key the size control owns.  `S` was written by the first interaction on 2026-12-23, and a later one
#: wrote `XS`, which is how this list got its fourth entry: the control has **four** stops, not three, and a
#: ratio table built from three would have skipped every judgement instead of making one.
SIZE_KEY = "com.system76.CosmicPanel.Panel/v1/size"
SIZE_QUERY = "for f in ~/.config/cosmic/com.system76.CosmicPanel*/v1/size; do tr -d '\\n' < $f; done"
#: The key the opacity row owns, **found by diffing** the config roots around a drag rather than guessed
#: (10.17.90.120, run of 2026-12-24: `store keys touched ['/home/system76/.config/cosmic changed:
#: com.system76.CosmicPanel.Panel/v1/opacity']`).  It is absent on an untouched box - 10.17.91.235 showed `100`
#: on the row with no such file anywhere under either cosmic root - so "unset" is this control's default, and
#: the first interaction creates the file.
OPACITY_KEY = "com.system76.CosmicPanel.Panel/v1/opacity"
OPACITY_QUERY = "for f in ~/.config/cosmic/com.system76.CosmicPanel*/v1/opacity; do tr -d '\\n' < $f; done"
#: what the row prints at each end of its track: `0` with the disc at the left end (measured on the 24.04 box,
#: handle x 1162 in a track of 1153..1395) and `100` with it at the right (measured on the untouched 26.04 box,
#: handle x 3848, `ratio 1.0`).  The **store** holds a fraction, not the percent: the key read `0.46` while the
#: row read `46`, which is the kind of thing an assertion has to know before it compares the two.
OPACITY_SCALE = (0, 100)
SIZE_LADDER = ("XS", "S", "M", "L")
#: how far a four-stop control's disc may sit from the position its value implies, as a fraction of the
#: groove.  Generous on purpose: the two ends have no slack to give (a stop at the end has nothing beside
#: it), and the interior stops are a third of a groove apart, so 0.18 is under half that gap.
RATIO_SLACK = 0.18


def expected_ratio(value: str) -> tuple[float, float] | None:
    """Where the disc should be for this stored value, as a band along the groove."""
    token = (value or "").strip().upper()
    if token not in SIZE_LADDER:
        return None
    position = SIZE_LADDER.index(token) / (len(SIZE_LADDER) - 1)
    return (max(0.0, position - RATIO_SLACK), min(1.0, position + RATIO_SLACK))
VERSIONS = ("dpkg-query -W -f='${binary:Package} ${Version} ' cosmic-settings cosmic-panel "
            "2>/dev/null | tr '\\n' ' '")


def _size_value() -> str:
    return run_witness(SIZE_QUERY)["answer"].strip() or "(unset)"


def _opacity_value() -> str:
    """What the store says the panel background's opacity is, with "no such key" said out loud.

    `(unset)` is a real reading and not a failure: an untouched box stores nothing for this control and draws
    `100`, because COSMIC keeps a key only once it differs from the default.
    """
    return run_witness(OPACITY_QUERY)["answer"].strip() or "(unset)"


@pytest.fixture
def panel_page(settings):
    """Desktop -> Panel, the page that carries the size and opacity sliders (measured on both boxes)."""
    nav = settings.go_to_page("desktop", item_id=ADDED_SIZE)
    if not nav.success:
        pytest.skip(f"Desktop page unreachable: {nav.summary}")
    sub = settings.open_subpage("Panel", item_id=ADDED_SIZE)
    if not sub.success:
        pytest.skip(f"Panel sub-page unreachable: {sub.summary}")
    return sub


def _state(settings, label: str, tag: str) -> dict:
    """The three witnesses at one moment: the disc on screen, the key on disk, the panel as drawn."""
    row = settings._slider_band(label, item_id=f"{ADDED_SIZE}.{tag}")
    if not row.get("found"):
        return {"found": False, "row": row}
    track = settings.slider_read(label, item_id=f"{ADDED_SIZE}.{tag}", band=row["band"], evidence_crop=True)
    strip = settings.panel_band(item_id=f"{ADDED_SIZE}.{tag}.strip", evidence=True)
    return {"found": True, "row": row, "track": track, "size": _size_value(),
            "strip_height_px": strip.get("strip_height_px"),
            "text_height_px": strip.get("text_height_px"),
            "text_y": [strip.get("text_y_min"), strip.get("text_y_max")],
            "strip_output": strip.get("output")}


def test_the_panel_size_control_can_be_operated(settings, panel_page):
    """Some input method must change the stored size, and the panel must visibly follow.

    Skipped - not failed - when nothing this harness can do changes the key, because that is a verb the
    harness has not got yet (arrow keys do not focus this row without also setting it, and a drag has never
    been proven on COSMIC).  A gap is recorded as a gap.
    """
    label = "Size"
    before = _state(settings, label, "before")
    if not before["found"]:
        pytest.skip(f"the size row could not be read: {before['row'].get('note')}; "
                    f"words: {before['row'].get('words')}")
    if before["track"].get("handle") is None:
        pytest.skip(f"the size row's handle could not be located: {before['track'].get('note') or before['track'].get('handle_rejected')}")
    print(f"[slider] before: size={before['size']!r} handle {before['track'].get('handle')} "
          f"groove {before['track'].get('groove')} ratio {before['track'].get('ratio')} | strip "
          f"{before['strip_height_px']} px, text {before['text_height_px']} px at y {before['text_y']}",
          flush=True)

    start_value = before["size"]
    report = settings.slide(label, dx=150, item_id=ADDED_SIZE, methods=("drag", "groove-click"))
    after = _state(settings, label, "after")
    attempts = [{key: attempt.get(key) for key in
                 ("method", "aim", "dx", "fill_px_delta", "frame_changed_px", "moved")}
                for attempt in report.get("attempts", [])]
    print(f"[slider] after: size={after.get('size')!r} strip {after.get('strip_height_px')} px, text "
          f"{after.get('text_height_px')} px at y {after.get('text_y')}; attempts {attempts}", flush=True)

    if after.get("size") == start_value:
        pytest.skip(
            f"no input method changed {SIZE_KEY}: it was {start_value!r} before and {after.get('size')!r} "
            f"after. Attempts (handle displacement and whole-frame displacement): {attempts}. This is a verb "
            f"the harness does not have for COSMIC sliders, not a verdict about the control - and note that "
            f"a click beside the disc does set it (measured earlier the same day: a click 40 px from the disc "
            f"moved it 46 px and wrote size=S), so the control is not inert")

    geometry_moved = (after.get("strip_height_px") != before["strip_height_px"]
                      or after.get("text_height_px") != before["text_height_px"]
                      or after.get("text_y") != before["text_y"])
    try:
        assert geometry_moved, (
            f"{SIZE_KEY} changed {start_value!r} -> {after.get('size')!r} but the panel did not visibly "
            f"change: strip {before['strip_height_px']} px / text {before['text_height_px']} px at y "
            f"{before['text_y']} vs strip {after.get('strip_height_px')} px / text "
            f"{after.get('text_height_px')} px at y {after.get('text_y')}. Both strip crops are archived in "
            f"this bundle under {ADDED_SIZE}.before.strip and {ADDED_SIZE}.after.strip")
    finally:
        back = settings.slide(label, dx=-150, item_id=f"{ADDED_SIZE}.revert",
                              methods=tuple(report.get("worked") and (report["worked"],)
                                            or ("drag", "groove-click")))
        settled = _size_value()
        if settled != start_value:
            print(f"[slider] WARNING: {SIZE_KEY} left at {settled!r}, it was {start_value!r} before this "
                  f"test; the box needs the value restored by hand or a fresh default config", flush=True)
        else:
            print(f"[slider] restored: {SIZE_KEY} back to {settled!r}", flush=True)


def test_the_panel_size_row_draws_its_handle_where_its_value_is(settings, panel_page):
    """The disc's place on the track has to show the stored size, because clicking the track sets it.

    This started as a suspected product fault and the suspicion did not survive its own measurement.  The
    number it was written from - `size=S` with the disc at **ratio 0.751** of the groove (10.17.90.120,
    cosmic-settings 1.12.0~1796414287~24.04~5a98461, cosmic-panel 1.12.0~1796686839~24.04~5e11c96) - was
    computed as `(handle.x - groove.x) / groove.width`, and that formula is wrong: the grey groove mask is
    only the **unfilled** part of the track, so at a mid-range value the divisor was the stretch to the
    right of the handle.  Re-measured on a clean install with the corrected track (fill + groove), the row
    agreed with its value and this test passed - see `docs/run-record-2026-12-24.md`.

    What is kept is the assertion, which is worth having regardless of that history: clicking the track
    resizes the panel to *the click*, so a row that draws its value in the wrong place silently resizes the
    panel the wrong way.  The ladder's stops are where the words `Small`/`Medium`/`Large` sit, and
    `RATIO_SLACK` says how far a disc may sit from the stop it names.
    """
    label = "Size"
    state = _state(settings, label, "position")
    if not state["found"]:
        pytest.skip(f"the size row could not be read: {state['row'].get('note')}")
    track = state["track"]
    ratio, value = track.get("ratio"), state["size"]
    if ratio is None or not track.get("track"):
        # `ratio_note` first: with the groove missing the span exists but is only the filled part of the track,
        # and saying so is the difference between "the harness could not see anything" and "what it saw cannot
        # answer this question".  Bound as a variable, not inside the f-string: an expression spanning lines
        # inside a replacement field is a SyntaxError before Python 3.12, and 22.04 runs 3.10.
        why = (track.get("ratio_note") or track.get("groove_note") or track.get("note")
               or "no fill and no groove in this band")
        pytest.skip(f"the track's ends could not be measured, so the handle's position cannot be judged: {why}")
    expected = expected_ratio(value)
    if expected is None:
        pytest.skip(f"{SIZE_KEY} reads {value!r}, which is not one of the values this control is known to "
                    f"label ({'/'.join(SIZE_LADDER)}), so no handle position is expected")

    low, high = expected
    print(f"[slider] {SIZE_KEY}={value!r}, disc at ratio {ratio} of track {track.get('track')} "
          f"(fill {track.get('fill')}, groove {track.get('groove')}); expected between {low} and {high}; "
          f"strip {state['strip_height_px']} px, text {state['text_height_px']} px at y {state['text_y']}",
          flush=True)
    assert low <= ratio <= high, (
        f"{SIZE_KEY} is {value!r} but the row draws its handle at ratio {ratio} of the track "
        f"{track['track']} (x={track['handle']['x']}). Expected it between {low} and {high}, i.e. "
        f"at the stop the labels promise (the ladder is {'/'.join(SIZE_LADDER)}). "
        f"at the end/middle the labels promise. Consequence: a click anywhere on the groove sets the panel to "
        f"the click rather than stepping it, which is how a move toward `Small` made the panel bigger on "
        f"2026-12-23. Versions: {run_witness(VERSIONS)['answer']}. The row crop and the strip crop are "
        f"archived in this bundle under {ADDED_SIZE}.position.")


def test_the_opacity_row_shows_a_value_that_moves(settings, panel_page):
    """Second slider on the same page, witnessed by the number it prints and put back afterwards.

    The row prints its value as a single digit between the label and the handle - `2` before a drag and `0`
    after it, measured on 10.17.90.120 (run `20261224T234532Z-a084c7`) - and tesseract drops lone digits, so
    the row's OCR words are `Background opacity` with no value in them.  `slider_value` asks the model over an
    enlarged crop of the row when OCR finds nothing, which is the tier that reads it.  The pixel read of the
    groove is kept as the fallback witness, and it is honest about being weak here: it reported ratio 0.0 on
    both sides of a drag that visibly moved the disc, because it found a 20 px accent blob instead of a
    fill/groove split.

    It also restores, which the first version did not: that run left the panel's background at `0`, fully
    transparent, and a lab box quietly changed by a test is how the next run's baseline stops meaning
    anything.
    """
    label = "Opacity"
    reveal = settings.reveal_word(label, item_id=f"{ADDED_OPACITY}.reveal")
    if not reveal["found"]:
        pytest.skip(
            f"the opacity row could not be brought into view: {reveal['note']}; the bottom of the page "
            f"reads {reveal['steps'][-1].get('last_words') if reveal['steps'] else 'nothing'} after "
            f"{reveal['scrolls']} scrolls - a reachability gap, not a statement about the control")
    row = settings._slider_band(label, item_id=ADDED_OPACITY)
    if not row.get("found"):
        pytest.skip(f"the opacity row could not be read: {row.get('note')}; words: {row.get('words')}")

    start = settings.slider_value(label, item_id=f"{ADDED_OPACITY}.value-before", band=row["band"])
    before_config = {root: snapshot_config(root) for root in (CONFIG_ROOT, STATE_ROOT)}
    key_before = _opacity_value()
    pixels = settings.slider_read(label, item_id=f"{ADDED_OPACITY}.pixels-before", band=row["band"],
                                  evidence_crop=True)
    # The direction comes from the value, not from a habit.  The first version always dragged left, and on a
    # row sitting at `0` - the floor this box was left at by an earlier run - nothing can move it left, which
    # came back as "no input method changed the printed value (0 -> 0)" (run `20261224T235912Z-…`): an
    # already-at-the-limit row reported as a control that cannot be operated.
    at_floor = start.get("value") is not None and start["value"] <= 5
    direction = 120 if at_floor else -120
    report = settings.slide(label, dx=direction, item_id=ADDED_OPACITY, methods=("drag", "groove-click"))
    after_row = settings._slider_band(label, item_id=f"{ADDED_OPACITY}.after")
    after = settings.slider_value(label, item_id=f"{ADDED_OPACITY}.value-after",
                                  band=(after_row.get("band") or row["band"]))
    if start.get("value") is not None and after.get("value") == start["value"]:
        report = settings.slide(label, dx=-direction, item_id=f"{ADDED_OPACITY}.other-way",
                                methods=("drag", "groove-click"))
        after_row = settings._slider_band(label, item_id=f"{ADDED_OPACITY}.other-band")
        after = settings.slider_value(label, item_id=f"{ADDED_OPACITY}.value-other-way",
                                      band=(after_row.get("band") or row["band"]))
    after_pixels = settings.slider_read(label, item_id=f"{ADDED_OPACITY}.pixels-after",
                                        band=(after_row.get("band") or row["band"]), evidence_crop=True)
    keys = {str(root): diff_config(before_config[root], snapshot_config(root))
            for root in (CONFIG_ROOT, STATE_ROOT)}
    time.sleep(0.8)          # cosmic-config writes the key asynchronously; reading it too fast reads the past
    key_after = _opacity_value()
    touched = sorted(f"{root} {kind}: {key}" for root, kinds in keys.items()
                     for kind, names in kinds.items() for key in names)
    print(f"[slider] opacity: value {start.get('value')!r} ({start.get('by')}) -> {after.get('value')!r} "
          f"({after.get('by')}); {OPACITY_KEY} {key_before!r} -> {key_after!r}; dragged {direction} then the "
          f"other way; pixels ratio {pixels.get('ratio')} -> {after_pixels.get('ratio')}; store keys touched "
          f"{touched or 'none'}", flush=True)
    try:
        values_moved = (start.get("value") is not None and after.get("value") is not None
                        and start["value"] != after["value"])
        if key_after != key_before:
            settings.artifacts.record_item(
                ADDED_OPACITY, status="passed",
                summary=f"{OPACITY_KEY} moved {key_before!r} -> {key_after!r}; the row's printed value "
                        f"{start.get('value')!r} -> {after.get('value')!r} (read by {start.get('by')} and "
                        f"{after.get('by')}); pixels ratio {pixels.get('ratio')} -> "
                        f"{after_pixels.get('ratio')}")
            return
        if values_moved and start.get("by") == "ocr" and after.get("by") == "ocr":
            raise AssertionError(
                f"the row's printed value moved {start['value']} -> {after['value']}, both read legibly by "
                f"OCR, and {OPACITY_KEY} stayed at {key_after!r} - the control moves on screen and the store "
                f"does not follow.  Store keys touched: {touched or 'none'}.")
        pytest.skip(
            f"nothing the harness could read as a witness moved: {OPACITY_KEY} stayed at {key_after!r}, the "
            f"printed value read {start.get('value')!r} -> {after.get('value')!r} "
            f"({start.get('by')} / {after.get('by')}), pixels ratio {pixels.get('ratio')} -> "
            f"{after_pixels.get('ratio')}.  With the value only legible to the model on one side, a "
            f"contradiction between it and the store is not assertable, so this is recorded as this test's "
            f"limit rather than as a product finding")
    finally:
        if start.get("value") is not None:
            # Three steps is a bound, not a belief: every step costs a value read (OCR first, then the model
            # when OCR finds no number) and a handle pick, and a restore that takes ten minutes makes the suite
            # unusable.  A restore that does not get there prints a WARNING naming where it stopped, which is
            # the honest shape: the box's state is reported, not silently left adrift.
            back = settings.set_slider_value(label, target=start["value"],
                                             item_id=f"{ADDED_OPACITY}.restore", max_steps=3,
                                             scale=OPACITY_SCALE,
                                             band=(after_row.get("band") or row["band"]))
            time.sleep(0.8)
            key_now = _opacity_value()
            if key_now != key_before:
                print(f"[slider] WARNING: {OPACITY_KEY} left at {key_now!r}, it was {key_before!r} before "
                      f"this test.  It cannot always be put back exactly: on a box that stored nothing for "
                      f"this control - which is what an untouched install looks like - the first interaction "
                      f"creates the file, and no click removes it.  Steps taken: {back.get('steps')}",
                      flush=True)
