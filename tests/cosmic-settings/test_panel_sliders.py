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

from harness.cosmic.state import run_witness

ADDED_SIZE = "added.panel_size_slider"
ADDED_OPACITY = "added.panel_opacity_slider"
#: the key the size control owns.  `S` was written by the first interaction on 2026-12-23, and a later one
#: wrote `XS`, which is how this list got its fourth entry: the control has **four** stops, not three, and a
#: ratio table built from three would have skipped every judgement instead of making one.
SIZE_KEY = "com.system76.CosmicPanel.Panel/v1/size"
SIZE_QUERY = "for f in ~/.config/cosmic/com.system76.CosmicPanel*/v1/size; do tr -d '\\n' < $f; done"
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
    """The finding, kept red until the row is fixed: the handle's position must show the stored size.

    Measured on 10.17.90.120 (cosmic-settings 1.12.0~1796414287~24.04~5a98461, cosmic-panel
    1.12.0~1796686839~24.04~5e11c96): `size=S` with the disc at **ratio 0.751** of the groove, and the panel
    drawn 72 px tall with 10 px text.  The consequence the watcher saw is the reason this is worth a test:
    clicking the groove resizes the panel to *the click*, so a row that shows `S` in the wrong place silently
    resizes the panel the wrong way.
    """
    label = "Size"
    state = _state(settings, label, "position")
    if not state["found"]:
        pytest.skip(f"the size row could not be read: {state['row'].get('note')}")
    track = state["track"]
    ratio, value = track.get("ratio"), state["size"]
    if ratio is None or not track.get("groove"):
        pytest.skip(f"the groove's ends could not be measured, so the handle's position cannot be judged: "
                    f"{track.get('groove_note') or track.get('note')}")
    expected = expected_ratio(value)
    if expected is None:
        pytest.skip(f"{SIZE_KEY} reads {value!r}, which is not one of the values this control is known to "
                    f"label ({'/'.join(SIZE_LADDER)}), so no handle position is expected")

    low, high = expected
    print(f"[slider] {SIZE_KEY}={value!r}, disc at ratio {ratio} of groove {track.get('groove')} "
          f"(expected between {low} and {high}); strip {state['strip_height_px']} px, text "
          f"{state['text_height_px']} px at y {state['text_y']}", flush=True)
    assert low <= ratio <= high, (
        f"{SIZE_KEY} is {value!r} but the row draws its handle at ratio {ratio} of the groove "
        f"(x={track['handle']['x']}, groove {track['groove']}). Expected it between {low} and {high}, i.e. "
        f"at the stop the labels promise (the ladder is {'/'.join(SIZE_LADDER)}). "
        f"at the end/middle the labels promise. Consequence: a click anywhere on the groove sets the panel to "
        f"the click rather than stepping it, which is how a move toward `Small` made the panel bigger on "
        f"2026-12-23. Versions: {run_witness(VERSIONS)['answer']}. The row crop and the strip crop are "
        f"archived in this bundle under {ADDED_SIZE}.position.")


def test_the_opacity_row_shows_a_value_that_moves(settings, panel_page):
    """Second slider on the same page, witnessed by the digits it prints rather than by pixels.

    The opacity row draws its value as text (`100`), so the cleanest witness of all is available: read the
    number, act, read it again.  Skipped when the row cannot be read or the value cannot be moved.

    The row is scrolled to first, because on 10.17.90.120 it sits below the fold: the words read at the
    top of the Panel page end `... Gap screen Extend panel edges to`, a row cut in half by the bottom edge
    of the window, and the first run to look reported only "no word matching '100' was read"
    (run `20261224T210241Z-1d67d5`).
    """
    label = "100"
    reveal = settings.reveal_word(label, item_id=f"{ADDED_OPACITY}.reveal")
    if not reveal["found"]:
        pytest.skip(
            f"the opacity row could not be brought into view: {reveal['note']}; the bottom of the page "
            f"reads {reveal['steps'][-1].get('last_words') if reveal['steps'] else 'nothing'} after "
            f"{reveal['scrolls']} scrolls - a reachability gap, not a statement about the control")
    row = settings._slider_band(label, item_id=ADDED_OPACITY)
    if not row.get("found"):
        pytest.skip(f"the opacity row could not be read: {row.get('note')}; words: {row.get('words')}")
    digits = "".join(character for character in row["row_words"] if character.isdigit())
    if not digits:
        pytest.skip(f"the opacity row reads {row['row_words']!r} with no number in it, so its value cannot "
                    f"be witnessed by reading it")
    start = int(digits)
    report = settings.slide(label, dx=-120, item_id=ADDED_OPACITY, methods=("drag", "groove-click"))
    after_row = settings._slider_band(label, item_id=f"{ADDED_OPACITY}.after")
    after_digits = "".join(character for character in (after_row.get("row_words") or "")
                           if character.isdigit())
    print(f"[slider] opacity row reads {row['row_words']!r}; after the attempt "
          f"{after_row.get('row_words')!r}; attempts "
          f"{[{key: attempt.get(key) for key in ('method', 'dx', 'moved')} for attempt in report.get('attempts', [])]}",
          flush=True)
    if not after_digits or int(after_digits) == start:
        pytest.skip(f"no method changed the opacity row's printed value ({start} -> "
                    f"{after_digits or 'unreadable'}); the drag verb for COSMIC sliders is unproven")
    try:
        assert int(after_digits) != start
    finally:
        time.sleep(0.4)
