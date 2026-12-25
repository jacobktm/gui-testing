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

Why the witness is ``pactl`` and not ``wpctl``, which is what the checklist's table predicted:
``wpctl get-volume @DEFAULT_AUDIO_SINK@`` answers one number (`Volume: 0.40`) and
``wpctl inspect`` on this box answers ``audio.channels = "2"`` and nothing else channel-shaped.  ``pactl list
sinks`` answers ``Volume: front-left: 26214 / 40% / -23.88 dB, front-right: …`` plus ``Mute:`` and
``Base Volume:`` - so the same query carries the balance item's witness (two channel numbers), the mute item's
(``Mute: yes``) and the amplification item's (base volume above 0 dB).  The default sink and source are resolved
by name first (``pactl get-default-sink``) because **this box has two sinks** - an HDMI stereo and the analog
stereo - and a test that compared the page against whichever alias happened to resolve would be checking a
device the row is not showing.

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

import re

import pytest

from harness.cosmic.state import run_witness

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ADDED_ROWS = "added.sound_page_rows"
ADDED_OUTPUT = "added.sound_output_volume"
ADDED_INPUT = "added.sound_input_volume"
ADDED_INDEPENDENCE = "added.sound_volumes_independent"

#: the row labels exactly as the page draws them, taken from the probe run quoted in the module docstring
OUTPUT_ROW = "Output volume"
INPUT_ROW = "Input volume"
#: what the two rows print at each end of their track: `0` at the left end, `100` at the right - the input row
#: was measured at `100` with its disc at the track's right end (x 1394, fill 220 px, ratio 1.0).  Amplification
#: would let a row read past 100, and its switch state was **not** measured by the probe, so a value above 100
#: is treated below as "this scale is wrong for this box" rather than aimed at.
SCALE = (0, 100)

#: resolved by name before anything is compared: see the module docstring on this box's two sinks
DEFAULT_SINK = "pactl get-default-sink 2>/dev/null"
DEFAULT_SOURCE = "pactl get-default-source 2>/dev/null"
LIST_SINKS = "pactl list sinks 2>/dev/null"
LIST_SOURCES = "pactl list sources 2>/dev/null"

#: `Volume: front-left: 26214 /  40% / -23.88 dB,   front-right: …` - one entry per channel
CHANNEL_VOLUME = re.compile(r"(front-[\w-]+|mono|[\w-]+):\s*\d+\s*/\s*(\d+)%", re.IGNORECASE)
#: `Base Volume: 65536 / 100% / 0.00 dB` - the amplification item's witness, kept in the reading even here
#: because a test that prints the whole state is a test a reviewer can check
BASE_VOLUME = re.compile(r"base volume:\s*\d+\s*/\s*(\d+)%", re.IGNORECASE)
MUTE_LINE = re.compile(r"^mute:\s*(yes|no)", re.IGNORECASE | re.MULTILINE)


def _device_state(which: str) -> dict:
    """The default sink's or source's name, per-channel percents, mute flag and base volume.

    `{}` means no witness - no `pactl`, no default, a server that words its output differently.  Every caller
    turns that into a skip, because a missing witness is this harness's gap and not the control's.

    This parses `stdout` and never `answer`: `answer` is the witness record's **display** field - whitespace
    collapsed and cut at 200 characters - which is right for a log line and wrong for a multi-line block.  A
    `pactl list sinks` answer is longer than 200 characters on a box with two sinks, and collapsed newlines
    would have made the block split find nothing.
    """
    default_query, list_query = ((DEFAULT_SINK, LIST_SINKS) if which == "sink"
                                 else (DEFAULT_SOURCE, LIST_SOURCES))
    name = run_witness(default_query)["stdout"].strip()
    if not name:
        return {}
    listing = run_witness(list_query)["stdout"]
    # Blocks start at `Sink #60` / `Source #61`; split on that heading and keep the one whose Name: is default.
    blocks = re.split(r"(?m)^(?:Sink|Source) #\d+\s*$", listing)
    block = next((chunk for chunk in blocks if re.search(rf"(?m)^\s*Name: {re.escape(name)}\s*$", chunk)), None)
    if block is None:
        return {"name": name, "note": f"{name} was not found in the output of {list_query!r}"}
    channels = {channel.lower(): int(percent) for channel, percent in CHANNEL_VOLUME.findall(block)}
    base = BASE_VOLUME.search(block)
    mute = MUTE_LINE.search(block)
    # `percent` is the **mean** of the channel percents, which is the same number as the slider only while the
    # balance is centred.  A box with the speakers shifted to one side has one channel above and one below the
    # slider's value, and that is exactly why the balance item cannot be asserted against this field: it has to
    # compare `channels` itself.  Both boxes were centred when this was measured (`Balance: 0.00`, FL == FR).
    return {"name": name, "channels": channels,
            "percent": round(sum(channels.values()) / len(channels)) if channels else None,
            "base_percent": int(base.group(1)) if base else None,
            "mute": (mute.group(1).lower() == "yes") if mute else None}


def _row_value(settings, label: str, *, item_id: str) -> dict:
    """The row, its band and the number it prints, or why it could not be had."""
    band = settings._slider_band(label, item_id=item_id)
    if not band.get("found"):
        return {"found": False, "note": band.get("note"), "words": band.get("words")}
    value = settings.slider_value(label, item_id=f"{item_id}.value", band=band["band"])
    return {"found": True, "band": band["band"], "row_words": band.get("row_words"),
            "value": value.get("value"), "by": value.get("by"), "note": value.get("note")}


@pytest.fixture
def sound_page(settings):
    """The Sound page, reached by its page key, before anything aims at it."""
    nav = settings.go_to_page("sound", item_id=ADDED_ROWS)
    if not nav.success:
        pytest.skip(f"Sound page unreachable: {nav.summary}")
    return nav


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


def _assert_row_writes_device(settings, label: str, which: str, *, item_id: str) -> None:
    row = _row_value(settings, label, item_id=item_id)
    if not row["found"]:
        pytest.skip(f"the {label!r} row could not be read: {row.get('note')}; words: {row.get('words')}")
    before = _device_state(which)
    if before.get("percent") is None:
        pytest.skip(f"no witness for the default {which} on this box ({before}), so {label!r} cannot be "
                    f"checked against the device it is labelled as controlling")
    if row["value"] is None:
        pytest.skip(f"the {label!r} row prints no readable number ({row.get('note')}), so an aim cannot be "
                    f"aimed at a value - the row's words are {row['row_words']!r}")
    if row["value"] > SCALE[1]:
        pytest.skip(f"the {label!r} row reads {row['value']}, past the {SCALE[1]} this harness measured as the "
                    f"track's end - amplification is on and the scale needs measuring with it, so aiming would "
                    f"be a guess")
    assert round(row["value"]) == before["percent"], (
        f"the {label!r} row reads {row['value']} while the {which} {before['name']} is at {before['percent']}% "
        f"({before['channels']}) - either the row does not show the device it is labelled as, or "
        f"`pactl get-default-{which}` is not the device this row drives.  Row words: {row['row_words']!r}")

    # Aim away from where it is and away from both ends: a row at 100 cannot go up, and a move the control
    # refuses looks exactly like an input method that does not work.
    aim = row["value"] - 25 if row["value"] >= 50 else row["value"] + 25
    moved = settings.set_slider_value(label, target=aim, item_id=item_id, band=row["band"],
                                      scale=SCALE, max_steps=3)
    after = _device_state(which)
    after_row = _row_value(settings, label, item_id=f"{item_id}.after")
    print(f"[sound] {label!r}: aimed at {aim} (reached={moved.get('reached')}), row {row['value']} -> "
          f"{after_row.get('value')!r}, {which} {before['percent']}% -> {after.get('channels')}; "
          f"steps {moved.get('steps')}", flush=True)
    try:
        assert after.get("percent") is not None and abs(after["percent"] - aim) <= 3, (
            f"{label!r} was aimed at {aim} and the row now reads {after_row.get('value')!r}, but the {which} "
            f"is at {after.get('percent')!r}% ({after.get('channels')}) - the control moved, or did not, and "
            f"the sound server does not agree with it.  Steps: {moved.get('steps')}")
        settings.artifacts.record_item(
            item_id, status="passed",
            summary=f"aimed at {aim}: the row read {row['value']} -> {after_row.get('value')!r} and the {which} "
                    f"{before['name']} went {before['percent']}% -> {after['percent']}% "
                    f"({after['channels']})")
    finally:
        back = settings.set_slider_value(label, target=before["percent"], item_id=f"{item_id}.restore",
                                         band=(after_row.get("band") or row["band"]), scale=SCALE,
                                         max_steps=3)
        settled = _device_state(which)
        if settled.get("percent") is None or abs(settled["percent"] - before["percent"]) > 3:
            print(f"[sound] WARNING: the {which} {before['name']} left at {settled.get('channels')}, it was "
                  f"at {before['percent']}% before this test (restore reached={back.get('reached')}, "
                  f"value={back.get('value')!r})", flush=True)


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
        for label, row, which, other, before in (
                (OUTPUT_ROW, output, "sink", "source", sink_before),
                (INPUT_ROW, source, "source", "sink", source_before)):
            if row.get("value") is None or before.get("percent") is None:
                continue
            aim = row["value"] - 20 if row["value"] >= 40 else row["value"] + 20
            settings.set_slider_value(label, target=aim, item_id=f"{ADDED_INDEPENDENCE}.{label}",
                                      band=row["band"], scale=SCALE, max_steps=3)
            own_after, other_after = _device_state(which), _device_state(other)
            readings[f"{label} aimed"] = aim
            readings[f"{which} after"] = own_after
            readings[f"{other} after"] = other_after
            print(f"[sound] {label!r} aimed at {aim}: its own {which} {before['percent']}% -> "
                  f"{own_after.get('percent')!r}%, the other {other} stayed at "
                  f"{other_after.get('percent')!r}%", flush=True)
            if own_after.get("percent") is None or other_after.get("percent") is None:
                # No answer from a witness is not evidence that a control did nothing, and it is certainly not
                # evidence that the two rows are wired together.
                continue
            untouched_before = (sink_before["percent"] if other == "sink" else source_before["percent"])
            assert abs(own_after["percent"] - before["percent"]) > 2, (
                f"aiming {label!r} at {aim} left its own {which} at {own_after['percent']}% - nothing moved, "
                f"so independence cannot be judged in this direction")
            assert abs(other_after["percent"] - untouched_before) <= 2, (
                f"aiming {label!r} at {aim} also moved the {other}: it went from {untouched_before}% to "
                f"{other_after['percent']}%.  The two rows are not independent, which is the second half of "
                f"this item's claim")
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
            settled = settings.set_slider_value(label, target=start,
                                                item_id=f"{ADDED_INDEPENDENCE}.{label}.final-restore",
                                                band=row["band"], scale=SCALE, max_steps=2)
            print(f"[sound] WARNING: {label!r} was left away from its starting value ({now['percent']}% vs "
                  f"{start}%); restore reached={settled.get('reached')} value={settled.get('value')!r}",
                  flush=True)
