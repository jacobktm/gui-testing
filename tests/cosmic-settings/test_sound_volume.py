"""The Sound page's two volume sliders, asserted on the sound server rather than on pixels.

Three of the COSMIC Settings checklist's seven Sound items are about the two volume rows, and the checklist's
own words for the hard one are *independently* (``docs/cosmic-settings-checklist.md``, Sound section):

    | output and input volume sliders work independently | drag each slider |
    | `wpctl get-volume` on the sink and the source, and that moving one leaves the other's value alone |

The page was read before any of this was written (``probes/sound_rows.py``, probe run
``20261225T012201Z-da3269``), and that measurement is what these tests are built on:

| row, as the page draws it | y | the number it prints | what the sound server said at the same moment |
| --- | --- | --- | --- |
| `Output volume  40  ——●` | 298 | `40` (OCR conf 95.2) | sink `…analog-stereo` at `front-left: 26214 / 40%` |
| `Balance  Left ——●—— Right` | 397 | none: the ends are words, not numbers | two channels, equal volumes |
| `Input volume  100 ——●` | 555 | `100` (OCR conf 96.7) | source `…analog-stereo.monitor` at `100%` |

The row's percent and the server's percent are the **same number twice**, which is what makes these items
assertable at the strongest level this harness has: aim the row at a number, then read that number back out of
the sound server.  No verdict here rests on a screenshot, though the row's own crop is archived on both sides of
every move, because a slider verdict should come with a picture of a disc in a place.

The witness is `pactl`, not the `wpctl` the checklist's table predicted, and the reading itself lives in
`harness/cosmic/audio.py` - that module's docstring carries the measurement (`wpctl inspect` on this box answers
`audio.channels = "2"` and nothing else channel-shaped, while `pactl list sinks` answers per-channel volume,
`Balance:`, `Mute:` and `Base Volume:` in one query) and the four rules the parser has to keep right.  The default
sink and source are resolved **by name**, because this box has two sinks and a test that compared the page against
whichever alias happened to resolve would be reading a device the row is not showing.

Two more things the page reading settles before a single click is aimed:

* **the two rows share the word ``volume``** (x 855 on the output row, x 843 on the input row), so a label has
  to be the whole phrase - `Output volume`, `Input volume`.  Asking for `Volume` gets whichever token sits
  furthest left, which is the input row: an "output volume" test written that way would have driven the
  microphone and reported success.
* **there is no `Mute` word on this page** (`'Mute': not a word on this page`), so the app-volume item's mute
  control is icon-only and belongs to the set-of-mark path, not to a word match.

Run: ``./pytest.sh -k sound_volume``.  These tests change the machine's audio levels; every one puts them back
in ``finally`` and prints a WARNING rather than asserting when the restoration did not land.
"""
from __future__ import annotations

import pytest

from harness.cosmic.audio import device_state as _device_state, settled_state

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ADDED_ROWS = "added.sound_page_rows"
ADDED_OUTPUT = "added.sound_output_volume"
ADDED_INPUT = "added.sound_input_volume"
ADDED_INDEPENDENCE = "added.sound_volumes_independent"

#: the row labels exactly as the page draws them, taken from the probe run quoted in the module docstring
OUTPUT_ROW = "Output volume"
INPUT_ROW = "Input volume"
#: what the two rows print at each end of their track: `0` at the left end, `100` at the right - the input row
#: was measured at `100` with its disc at the track's right end (x 1394, fill 220 px, ratio 1.0).  A row reading
#: above 100 means amplification is on and this scale is wrong for this box, which is said out loud rather than
#: aimed at; `test_sound_amplification.py` is the file that establishes that state on purpose.
SCALE = (0, 100)

# The sound-server reading lives in `harness/cosmic/audio.py`, shared with the amplification test and with
# `probes/sound_rows.py`.  It used to be copied into this file, which is how a parse bug gets to disagree with
# itself in two places; the four things that parser has to get right - resolve the device by name, read `stdout`
# not `answer`, take channels from the `Volume:` line only, and treat `percent` as a mean - are documented there.


def _row_value(settings, label: str, *, item_id: str) -> dict:
    """The row, its band and the number it prints, or why it could not be had."""
    return settings.slider_row(label, item_id=item_id)


def test_the_sound_page_shows_an_output_and_an_input_volume_row(settings, sound_page):
    """Both sliders are on the page, and each one shows the number its device is at.

    Nothing is actuated, so this reads as a description of the page - which is the level the item asks for
    before any of the drag items can mean anything.
    """
    output = _row_value(settings, OUTPUT_ROW, item_id=f"{ADDED_ROWS}.rows")
    source = _row_value(settings, INPUT_ROW, item_id=f"{ADDED_ROWS}.rows")
    if not (output["found"] and source["found"]):
        pytest.skip(f"the Sound page does not read as two volume rows: output={output.get('note')!r} "
                    f"({output.get('words')}), input={source.get('note')!r} ({source.get('words')})")
    sink, microphone = _device_state("sink"), _device_state("source")
    if sink.get("percent") is None or microphone.get("percent") is None:
        pytest.skip(f"no per-device witness on this box: sink={sink} source={microphone}")
    print(f"[sound] {OUTPUT_ROW!r} reads {output['value']!r} and {sink['name']} is at {sink['channels']}; "
          f"{INPUT_ROW!r} reads {source['value']!r} and {microphone['name']} is at {microphone['channels']}",
          flush=True)
    assert output["value"] is not None and source["value"] is not None, (
        f"both rows are on the page - {output['row_words']!r} and {source['row_words']!r} - but at least one "
        f"prints no number this harness can read: {output.get('note')} / {source.get('note')}")
    # Recorded after the assertion, so an item can never carry a `passed` verdict alongside a failure.
    settings.artifacts.record_item(
        ADDED_ROWS, status="passed",
        summary=f"{OUTPUT_ROW!r} reads {output['value']!r} against {sink['name']} at {sink['percent']}%, "
                f"{INPUT_ROW!r} reads {source['value']!r} against {microphone['name']} at "
                f"{microphone['percent']}%")


def test_the_output_volume_row_writes_the_sink(settings, sound_page):
    """The row's claim, witnessed in the sound server: aim the output slider and the sink moves to match."""
    _assert_row_writes_device(settings, OUTPUT_ROW, "sink", item_id=ADDED_OUTPUT)


def test_the_input_volume_row_writes_the_source(settings, sound_page):
    """The same claim on the other slider, in its own test so a failure names the right one."""
    _assert_row_writes_device(settings, INPUT_ROW, "source", item_id=ADDED_INPUT)


def _plausible_value(settings, label: str, row: dict, *, item_id: str) -> int | None:
    """The row's number when it sits inside the scale this harness measured — re-read once before deciding.

    Measured on 2026-12-25 (sound-vol6.log): the Input row read `385` twice — row words `['&', '385',
    'volume', 'put']`, a noise glyph fused onto the printed `85` — while the source sat at 85%, and a fresh
    no-press survey of the identical state (sound-survey3.log) read no such number anywhere on the page.  A
    phantom number is not aimed at: `385` became an aim of `365`, a drag cascade, a clamp at 100, and a
    restore that never reached 85.  One re-read separates "the row really reads that" from one bad crop; when
    both reads are out of range the answer is None — this harness has no usable reading, which is its own gap
    and never a product verdict.
    """
    value = row.get("value")
    if value is not None and SCALE[0] <= value <= SCALE[1]:
        return value
    if value is not None:
        again = _row_value(settings, label, item_id=f"{item_id}.reread")
        if again.get("value") is not None and SCALE[0] <= again["value"] <= SCALE[1]:
            print(f"[sound] {label!r} read {value}, outside the {SCALE[0]}-{SCALE[1]} this harness measured; "
                  f"the re-read says {again['value']} and is the one used", flush=True)
            return again["value"]
    return None


def _assert_row_writes_device(settings, label: str, which: str, *, item_id: str) -> None:
    row = _row_value(settings, label, item_id=item_id)
    if not row["found"]:
        pytest.skip(f"the {label!r} row could not be read: {row.get('note')}; words: {row.get('words')}")
    before = _device_state(which)
    if before.get("percent") is None:
        pytest.skip(f"no witness for the default {which} on this box ({before}), so {label!r} cannot be "
                    f"checked against the device it is labelled as controlling")
    value = _plausible_value(settings, label, row, item_id=item_id)
    if value is None:
        pytest.skip(f"the {label!r} row has no usable number inside the {SCALE[0]}-{SCALE[1]} this harness "
                    f"measured (first read {row['value']!r}, note {row.get('note')!r}, row words "
                    f"{row['row_words']!r}) - aiming would be a guess, and that is this harness's reading "
                    f"gap, not the row's verdict")
    row["value"] = value
    assert round(row["value"]) == before["percent"], (
        f"the {label!r} row reads {row['value']} while the {which} {before['name']} is at {before['percent']}% "
        f"({before['channels']}) - either the row does not show the device it is labelled as, or "
        f"`pactl get-default-{which}` is not the device this row drives.  Row words: {row['row_words']!r}")

    # Aim away from where it is and away from both ends: a row at 100 cannot go up, and a move the control
    # refuses looks exactly like an input method that does not work.
    aim = row["value"] - 25 if row["value"] >= 50 else row["value"] + 25
    moved = settings.set_slider_value(label, target=aim, item_id=item_id, band=row["band"],
                                      scale=SCALE, max_steps=3)
    # `settled_state`, not one read: measured on this box, the page draws the new number before `pactl` reports
    # it, and a single read right after the press answered the *previous* value twice in one run.
    after = settled_state(which, aim)
    after_row = _row_value(settings, label, item_id=f"{item_id}.after")
    print(f"[sound] {label!r}: aimed at {aim} (reached={moved.get('reached')}), row {row['value']} -> "
          f"{after_row.get('value')!r}, {which} {before['percent']}% -> {after['channels']}; "
          f"server agreed after {after.get('attempts')} read(s); steps {moved.get('steps')}", flush=True)
    try:
        # The verdict is the checklist's claim, not my cascade's success.  Measured (sound-vol9.log,
        # 2026-12-25): the input row's press tier refused (groove invisible at 85, `track_complete: False`),
        # the first drag's button-down landed 73 px off the handle and - the press jumps the value - set it
        # to ~50 before the drag had moved anything, and the halved-gain cascade stopped at 47, aimed at 60.
        # Row and server had agreed at **every step** (24/24, 33/33, 47/47): the row writes the source;
        # what failed was this harness's reach.  So: the row and the device must move **together** (that is
        # the claim), they must still **agree** (page-vs-server, the strongest form), and the target
        # tolerance is only asserted when the machinery reports it actually landed on the number.
        actuated = bool(moved.get("reached")) or any(s.get("worked") for s in moved.get("steps", []))
        row_after = after_row.get("value")
        if not actuated and row_after == row["value"] and after.get("percent") == before["percent"]:
            pytest.skip(f"no input method moved {label!r} at all (steps {moved.get('steps')}, row still "
                        f"{row_after!r}, {which} still {after.get('percent')}%) - this harness found no "
                        f"working verb on this row, which is a tooling gap and never the row's verdict")
        moved_row = row_after is not None and abs(row_after - row["value"]) > 1
        moved_dev = after.get("percent") is not None and abs(after["percent"] - before["percent"]) > 1
        assert moved_row == moved_dev, (
            f"{label!r}: the row went {row['value']} -> {row_after!r} but the {which} went "
            f"{before['percent']}% -> {after.get('percent')!r}% ({after.get('channels')}) - one moved and "
            f"the other did not, and that split is exactly what this item claims does not happen")
        assert row_after is not None and after.get("percent") is not None \
                and abs(row_after - after["percent"]) <= 1, (
            f"{label!r} reads {row_after!r} while the {which} is at {after.get('percent')}% "
            f"({after.get('channels')}) - after this test's own presses the page and the sound server "
            f"disagree about the same device")
        if moved.get("reached"):
            assert abs(after["percent"] - aim) <= 3, (
                f"{label!r} was landed on {aim} by the harness's own count, yet the {which} sits at "
                f"{after['percent']}% (row {row_after}) - the page aimed true to its printed scale and the "
                f"device did not follow")
        else:
            print(f"[sound] NOTE: {label!r} stopped at {row_after}, aimed at {aim} - this harness's cascade "
                  f"{moved.get('note') or '(drags exhausted)'}; what this test witnessed is the row's own "
                  f"claim - the {which} tracked the row's number step for step "
                  f"({row_after} on the page, {after['percent']}% in the server)", flush=True)
        settings.artifacts.record_item(
            item_id, status="passed",
            summary=f"aimed at {aim} (reached={moved.get('reached')}): the row read {row['value']} -> "
                    f"{row_after!r} and the {which} {before['name']} went {before['percent']}% -> "
                    f"{after['percent']}% ({after['channels']})")
    finally:
        back = settings.set_slider_value(label, target=before["percent"], item_id=f"{item_id}.restore",
                                         band=(after_row.get("band") or row["band"]), scale=SCALE,
                                         max_steps=3)
        settled = settled_state(which, before["percent"])
        if settled.get("percent") is None or abs(settled["percent"] - before["percent"]) > 3:
            print(f"[sound] WARNING: the {which} {before['name']} left at {settled.get('channels')}, it was "
                  f"at {before['percent']}% before this test (restore reached={back.get('reached')}, "
                  f"value={back.get('value')!r}, settled={settled.get('settled')} after "
                  f"{settled.get('attempts')} read(s))", flush=True)


def test_the_two_volume_rows_are_independent(settings, sound_page):
    """Both directions, because *independently* is the claim: moving one row must not move the other.

    A test that only ever moved the output slider would pass on a build where both rows drive one control,
    which is exactly the failure this item exists to catch.
    """
    output = _row_value(settings, OUTPUT_ROW, item_id=f"{ADDED_INDEPENDENCE}.output")
    source = _row_value(settings, INPUT_ROW, item_id=f"{ADDED_INDEPENDENCE}.input")
    sink_before, source_before = _device_state("sink"), _device_state("source")
    if not (output["found"] and source["found"]):
        pytest.skip(f"independence needs both rows and one could not be read: output={output.get('note')!r} "
                    f"input={source.get('note')!r}")
    if sink_before.get("percent") is None or source_before.get("percent") is None:
        pytest.skip(f"no witness for one of the devices: sink={sink_before} source={source_before}")
    readings: dict = {"sink": sink_before, "source": source_before}
    try:
        for label, row, which, other, _ in (
                (OUTPUT_ROW, output, "sink", "source", None),
                (INPUT_ROW, source, "source", "sink", None)):
            # A reading outside the measured scale is dropped, never aimed at - the `385` phantom measured in
            # sound-vol6.log drove a whole cascade from a fused noise glyph.  One direction dropping does not
            # drop the other; the guard after the loop decides whether anything was witnessed at all.
            value = _plausible_value(settings, label, row, item_id=f"{ADDED_INDEPENDENCE}.{label}.value")
            if value is None:
                print(f"[sound] {label!r} has no usable row number for independence (read "
                      f"{row.get('value')!r}, row words {row.get('row_words')!r}); this direction is dropped "
                      f"rather than aimed at a guess", flush=True)
                continue
            row["value"] = value
            # Both devices are read **immediately before** the aim, not once at the start of the test.  The
            # first version compared the untouched device against the test's opening reading, and failed with
            # "aiming 'Input volume' also moved the sink: 60% -> 50%" when the real story was that the *previous*
            # iteration had driven the sink and its own restore had stopped short.  One press, two readings: the
            # interval being asserted about has to contain exactly one actuation.
            own_before, other_before = _device_state(which), _device_state(other)
            if own_before.get("percent") is None or other_before.get("percent") is None:
                continue
            aim = row["value"] - 20 if row["value"] >= 40 else row["value"] + 20
            settings.set_slider_value(label, target=aim, item_id=f"{ADDED_INDEPENDENCE}.{label}",
                                      band=row["band"], scale=SCALE, max_steps=3)
            # The own device is read until it agrees; the other one is read **after** that, which is the
            # conservative order for this claim.  A single immediate read could catch the other device before a
            # cross-device effect had reached the server, and pass independence on a build that has one.
            own_after = settled_state(which, aim)
            other_after = _device_state(other)
            readings[f"{label} aimed"] = aim
            readings[f"{which} before"] = own_before
            readings[f"{which} after"] = own_after
            readings[f"{other} before"] = other_before
            readings[f"{other} after"] = other_after
            print(f"[sound] {label!r} aimed at {aim}: its own {which} {own_before['percent']}% -> "
                  f"{own_after.get('percent')!r}%, the other {other} {other_before['percent']}% -> "
                  f"{other_after.get('percent')!r}%", flush=True)
            if own_after.get("percent") is None or other_after.get("percent") is None:
                # No answer from a witness is not evidence that a control did nothing, and it is certainly not
                # evidence that the two rows are wired together.
                continue
            assert abs(own_after["percent"] - own_before["percent"]) > 2, (
                f"aiming {label!r} at {aim} left its own {which} at {own_after['percent']}% - nothing moved, "
                f"so independence cannot be judged in this direction")
            assert abs(other_after["percent"] - other_before["percent"]) <= 2, (
                f"aiming {label!r} at {aim} also moved the {other}: it went from {other_before['percent']}% to "
                f"{other_after['percent']}%.  The two rows are not independent, which is the second half of "
                f"this item's claim")
        # The floor: a direction is dropped when its row's number is unusable or a device answers nothing, so
        # it is possible - correctly - to reach the end having aimed at nothing.  A pass would then be a lie;
        # the skip says so, and sound-vol6.log is the cost of the alternative, aiming from a phantom `385`.
        if not any(k.endswith(" aimed") for k in readings):
            pytest.skip(f"independence witnessed no aim in either direction (readings: {readings}) - with both "
                        f"directions dropped there is nothing to judge, and inventing an aim from an unusable "
                        f"reading is the failure mode this test now refuses")
    finally:
        settings.artifacts.record_item(ADDED_INDEPENDENCE, summary=f"readings: {readings}",
                                       metadata={"readings": readings})
        # The safety net checks the device before it drives anything: each row has already been aimed once, and
        # every restore costs a value read and a press, so a blind second restore of an unchanged row is minutes
        # of GUI work spent to prove nothing.
        for label, row, which, start in ((OUTPUT_ROW, output, "sink", sink_before["percent"]),
                                         (INPUT_ROW, source, "source", source_before["percent"])):
            if not row.get("found"):
                continue
            now = _device_state(which)
            if now.get("percent") is None or abs(now["percent"] - start) <= 3:
                continue
            back = settings.set_slider_value(label, target=start,
                                             item_id=f"{ADDED_INDEPENDENCE}.{label}.final-restore",
                                             band=row["band"], scale=SCALE, max_steps=2)
            # The WARNING has to be about the device, read after the restore.  The first version printed the
            # **pre**-restore reading and said the box was left wrong - twice in one run, on rows that the
            # restore had in fact reached (`reached=True value=51`, `value=70`), because the reading it quoted
            # was taken before the press.  A warning that misquotes the box is worse than no warning.
            landed = settled_state(which, start)
            if landed.get("percent") is None or abs(landed["percent"] - start) > 3:
                print(f"[sound] WARNING: {label!r} was left away from its starting value: the {which} reads "
                      f"{landed.get('channels')} and should be at {start}% (restore reached="
                      f"{back.get('reached')} value={back.get('value')!r}, settled={landed.get('settled')} "
                      f"after {landed.get('attempts')} read(s))", flush=True)
            else:
                print(f"[sound] {label!r} restored to {landed['percent']}% for the {which} "
                      f"(server agreed after {landed.get('attempts')} read(s))", flush=True)
