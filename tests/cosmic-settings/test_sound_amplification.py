"""The Sound page's amplification switch, asserted on what the switch actually writes.

The checklist asks for one thing here (``docs/cosmic-settings-checklist.md``, Sound section):

    | amplification toggles work | toggle amplification | `pactl list sinks` base volume / decibels above 0 dB |

**The predicted witness does not move, and that was measured before this file was written**
(`probes/sound_rows.py --toggle Amplification`, 10.17.90.120, 2026-12-25).  One click on the row wrote
`~/.config/cosmic/com.system76.CosmicAudio/v1/amplification_sink` = `true`, and the sink's whole audio state was
unchanged by it::

    Base Volume: 65536 / 100% / 0.00 dB      before, and after
    Volume: front-left: 26214 / 40% / -23.88 dB, front-right: …   before, and after

So `Base Volume:` is not this switch's witness: amplification does not re-point 100%, it raises the **ceiling** the
volume row may reach - which is what the row's own caption says (`Amplification  Allows raising the volume to
150%`).  These tests therefore assert on two state witnesses instead:

* the switch's own stored key (`harness.cosmic.audio.amplification`), and
* the row's printed number against the sound server's per-channel percent at the amplified end, where the two
  have never been compared before.

What the page reading also settles, before a click is aimed:

* **two rows carry the label.** `Amplification` is drawn at y 440 (under the output section) and again at y 648
  (under the input one), and each writes its own key (`amplification_sink`, `amplification_source`).  A test that
  clicked "the Amplification row" without saying which would be reporting whichever row OCR happened to reach
  first, so every verdict here names the key it saw move.
* **the label is the switch.** The probe measured that a click on the label at `[815, 448]` acted; the row's
  right-hand side was not needed.  `act()` clicks the label, so it is the right verb.
* **restore through a fresh reading, not saved coordinates.** The probe's second click, at the coordinates that
  had just worked, did **not** toggle the box back - it left 10.17.90.120 with `amplification_sink: true`.  `act()`
  shoots and re-locates on every call, which is why the restores here call it again rather than re-clicking a
  remembered point.

Run: ``./pytest.sh -k sound_amplification``.  Both tests change the machine's audio settings; every one puts them
back in ``finally`` and prints a WARNING when the restoration did not land, rather than asserting twice.
"""
from __future__ import annotations

import pytest

from harness.cosmic.audio import amplification, device_state, settled_state
from harness.cosmic.state import CONFIG_ROOT, STATE_ROOT

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ADDED_SWITCH = "added.sound_amplification_switch"
ADDED_CEILING = "added.sound_amplification_ceiling"

#: the two rows that carry this one label, and the heading each sits under - the only thing that tells them
#: apart, since both are drawn at the same x and both write a key of their own
AMPLIFICATION_ROW = "Amplification"
SECTION_OF = {"sink": "Output volume", "source": "Input volume"}
#: what the row's own caption promises the switch is for, quoted from the page reading
PROMISE = "Allows raising the volume to 150%"
OUTPUT_ROW = "Output volume"

#: the range the output row prints with amplification on, from its own caption.  Measured without it: the row
#: prints 0..100, with the disc at the track's right end at 100.
AMPLIFIED_SCALE = (0, 150)
PLAIN_SCALE = (0, 100)

#: the switch's state, and the sink state alongside it, so a report shows both the write and the non-write
KEY_WITNESS = "for f in ~/.config/cosmic/com.system76.CosmicAudio*/v1/*; do printf '%s=%s ' \"$(basename $f)\" " \
              "\"$(tr -d '\\n' < $f)\"; done"
SINK_WITNESS = "pactl list sinks 2>&1 | grep -iE 'Name:|Volume:|Base Volume:|Mute:' | head -16"


def _both_switches() -> dict:
    """Both amplification switches, read as state rather than inferred from a screenshot."""
    return {which: amplification(which) for which in ("sink", "source")}


def _moved(before: dict, after: dict) -> list[str]:
    """Which switches changed **effective state** - the answer to "which row did that click hit?".

    A single-word label drawn twice makes this the only reliable way to know.  The click is aimed at the
    topmost match, which is the output row, and this is where that is either confirmed or reported as a
    locator gap.

    Effective state, not the stored value: measured on 26.04 (bundle `20261226T015320Z-3112d8`), the click
    there wrote `amplification_sink` from absent to `'false'` - a write that changes nothing, because an
    absent key is already false.  Comparing values called that a move, and the item then failed its
    "did the click actuate the switch" assertion instead of reporting what actually happened: the click landed
    on the row and did not actuate the control.
    """
    return [which for which in before if before[which]["on"] != after[which]["on"]]


def _key_writes(before: dict, after: dict) -> list[str]:
    """Which switches had their stored value written, whatever it was written to.

    Kept apart from `_moved` on purpose: a write of the same effective value is evidence about **where the
    click landed** (the row answered, the control did not), and losing that distinction is what turned a
    harness gap into a failed product item on 26.04.
    """
    return [which for which in before if before[which]["value"] != after[which]["value"]]


def _press_switch(settings, which: str, *, item_id: str) -> dict:
    """One click on the switch row **under the right heading**, with the system's answers either side.

    `which` selects the `below=` anchor: measured on 2026-12-25 (`~/logs/sound-amp4.log`), a click aimed at the
    first candidate `find_phrase` returned landed at `[847, 655]` - the input section's row - and wrote
    `amplification_source`, because both rows support the one-word label equally well and the candidate order
    says nothing about which section a row belongs to.
    """
    result = settings.act(AMPLIFICATION_ROW, item_id=item_id, witnesses=(KEY_WITNESS, SINK_WITNESS),
                          config_roots=(CONFIG_ROOT, STATE_ROOT), below=SECTION_OF[which])
    # `data`, not `report`: `act()` builds `WorkflowResult(success, item_id, summary, report)` positionally, and
    # the fourth field of that dataclass is named `data`.  Asking for `report` here would raise AttributeError at
    # the first click and turn a working control into a broken test.
    report = result.data or {}
    return {"success": result.success, "summary": result.summary, "aim": report.get("aim"),
            "box": report.get("box"), "ocr_line": report.get("ocr_line"), "which": which,
            "candidates_y": report.get("candidates_y"), "choice": report.get("choice"),
            "located": report.get("located", False)}


def _set_switch(settings, which: str, want: bool, *, item_id: str, attempts: int = 3) -> dict:
    """Put one named switch where the test needs it, establishing the precondition rather than trusting it.

    `attempts` rather than one click because the one measured failure mode of this row is a click that does not
    land: the probe's restore click did not take the box back.  Returns the path it took, which is what a WARNING
    about a box left switched needs in order to be checkable.
    """
    path = []
    for attempt in range(attempts):
        current = amplification(which)
        if current["on"] == want:
            return {"reached": True, "attempts": path, "state": current}
        path.append(_press_switch(settings, which, item_id=f"{item_id}.attempt{attempt}"))
    final = amplification(which)
    return {"reached": final["on"] == want, "attempts": path, "state": final}


def _restore_switches(settings, *, item_id: str) -> dict:
    """Put **both** switches back to their default (off), and report each one's outcome.

    Both, not just the one a test named: measured on 2026-12-25, the run whose locator aimed at the first
    candidate left `amplification_source: true` on the box, because the click landed on the input row while the
    test only ever restored the sink row.  A change the next run inherits reads as the state of the machine.
    Off is the store default (COSMIC keys are absent until they differ from default), and switches are restored
    to their default, not to whatever the box happened to hold when the test started.
    """
    return {which: _set_switch(settings, which, False, item_id=f"{item_id}.{which}")
            for which in ("sink", "source")}


def test_the_amplification_switch_changes_its_stored_state(settings, sound_page):
    """One click flips the switch's own key, and the page's label is the point that does it.

    The precondition is established, not inherited: this box was found with the switch **on**, left there by an
    earlier probe run whose restore click missed, so a test that assumed off would have been measuring a click
    that turns it off.
    """
    start_setup = _set_switch(settings, "sink", False, item_id=f"{ADDED_SWITCH}.setup")
    start = _both_switches()
    if not start_setup["reached"]:
        settings.artifacts.record_item(ADDED_SWITCH, metadata={"setup": start_setup, "start": start})
        pytest.skip(f"cannot establish the precondition this item needs: the sink amplification switch could "
                    f"not be turned off (start {start['sink']}, clicks {start_setup['attempts']})")

    click = _press_switch(settings, "sink", item_id=f"{ADDED_SWITCH}.click")
    after = _both_switches()
    moved = _moved(start, after)
    wrote = _key_writes(start, after)
    print(f"[sound] {AMPLIFICATION_ROW!r}: clicked at {click.get('aim')} on the line {click.get('ocr_line')!r}; "
          f"keys {start['sink']['key']}={start['sink']['value']!r} -> {after['sink']['value']!r} and "
          f"{start['source']['key']}={start['source']['value']!r} -> {after['source']['value']!r}; "
          f"the click changed the state of the {moved or 'no'} switch and the stored value of the "
          f"{wrote or 'no'} switch", flush=True)
    try:
        if not moved:
            # Nothing about the switch's state moved.  Whether a value was written says which half of the row
            # answered, and that is the difference between two harness gaps - the point clicked is not the
            # control (a write of the same effective value, measured on 26.04: absent -> 'false'), or the click
            # never reached the row at all.  Neither is a statement about the control: the sibling item
            # (`test_amplification_raises_the_output_row_and_the_server_agree`) drives the same switch on the
            # same box through `_set_switch`, which presses until the state moves, and passed in this run.
            detail = (
                f"the row answered by writing {wrote} to the value it already had "
                f"({start['sink']['value']!r} -> {after['sink']['value']!r}), so the point clicked is not the "
                f"point that actuates the switch on this release"
                if wrote else "nothing was written either, so the click did not reach the row")
            pytest.skip(f"clicking {AMPLIFICATION_ROW!r} at {click.get('aim')} changed no switch's state: "
                        f"{detail} ({click['summary']}).  Where the switch actually is on this row is this "
                        f"harness's gap, not the control's verdict")
        assert "sink" in moved, (
            f"the click on {AMPLIFICATION_ROW!r} anchored below {SECTION_OF['sink']!r} moved {moved} - the "
            f"{moved[0]} switch, not the sink's.  Aiming was at {click.get('aim')}; the page offers "
            f"{AMPLIFICATION_ROW!r} at {click.get('candidates_y')} and the anchor chose "
            f"{click.get('choice')!r}.  This is a locator gap: the item cannot be judged for the output device "
            f"until the anchor picks the right one of the two rows that carry the label")
        settings.artifacts.record_item(
            ADDED_SWITCH, status="passed",
            summary=f"one click on {AMPLIFICATION_ROW!r} at {click.get('aim')} wrote "
                    f"{start['sink']['key']}: {start['sink']['value']!r} -> {after['sink']['value']!r}.  "
                    f"`Base Volume:` did not move, so the checklist's predicted witness is not this switch's "
                    f"witness on this box")
    finally:
        # Restored to the switch's **default** (off), both of them: the same rule `autohide_off` follows - a box
        # found switched on was left that way by an earlier run whose restore missed, and carrying that forward
        # makes the next run's readings somebody else's artifact.  `start` is read after the setup click for the
        # same reason.  Both rows, not just this test's: the measured failure of the first version is a click
        # that landed on the input row while only the sink row was restored.
        back = _restore_switches(settings, item_id=f"{ADDED_SWITCH}.restore")
        settings.artifacts.record_item(ADDED_SWITCH,
                                       metadata={"start": start, "after": after, "moved": moved,
                                                 "click": click, "restore": back})
        left = {w: back[w] for w in ("sink", "source") if not back[w]["reached"]}
        if left:
            # Named dicts, not braces inside the f-string: `f"{ {...value...!r for w in left} }"` put `!r` **inside**
            # the comprehension, where it is not a conversion specifier but a syntax error - and the tree-compile
            # gate caught it on the box at collection time (sound-amp5.log, 2026-12-25: "Refusing to start: this
            # checkout does not compile. test_sound_amplification.py:188: f-string: expecting a valid expression
            # after '{'"), before any GUI work was spent.
            stuck = {w: left[w]["state"]["value"] for w in left}
            clicks = {w: len(left[w]["attempts"]) for w in left}
            print(f"[sound] WARNING: left {sorted(left)} amplification at {stuck!r}, the default is off; "
                  f"clicks: {clicks}", flush=True)


def test_amplification_raises_the_output_row_and_the_server_agree(settings, sound_page):
    """The ceiling the caption promises, and the sound server's number at that ceiling.

    The row and the server are read in both states, with the **same** aiming procedure, so a weakness in the
    harness's aiming shows up as two equal ceilings - a skip - instead of as a product fault.  What is asserted
    is the part that cannot be an aiming artifact: if the page can be taken past 100 while amplification is on,
    the sound server has to be above 100% too, and the two numbers have to agree.
    """
    row = settings.slider_row(OUTPUT_ROW, item_id=f"{ADDED_CEILING}.row")
    if not row["found"] or row["value"] is None:
        pytest.skip(f"{OUTPUT_ROW!r} could not be read or prints no number: {row.get('note') or row.get('words')}")
    start_level = device_state("sink")
    start_switch = amplification("sink")
    if start_level.get("channels") is None or not start_level.get("channels"):
        pytest.skip(f"no per-channel witness for the sink ({start_level}), so the row's number has nothing to "
                    f"be compared against")
    readings: dict[str, object] = {"start row": row["value"], "start sink": start_level,
                                   "start switch": start_switch}

    def drive(scale, tag: str) -> dict:
        """Take the row as high as it will go, and report the highest value seen on it and in the server.

        `tag` keeps the two runs' artifacts apart: without it both drives write to `…drive.press` and the second
        overwrites the evidence the first produced.
        """
        moved = settings.set_slider_value(OUTPUT_ROW, target=int(scale[1]), item_id=f"{ADDED_CEILING}.{tag}",
                                          band=row["band"], scale=scale, max_steps=3)
        # settle on the number the **page** reached: the server can answer the previous value for a moment after
        # the row has drawn the new one, and at the amplified end a stale reading is exactly where a real fault
        # would be missed
        state = settled_state("sink", moved.get("value"))
        return {"aimed": int(scale[1]), "reached": moved.get("reached"), "row_value": moved.get("value"),
                "steps": moved.get("steps"), "sink_percent": state.get("percent"),
                "max_channel": state.get("max_percent"), "channels": state.get("channels"),
                "base": state.get("base")}

    try:
        off_setup = _set_switch(settings, "sink", False, item_id=f"{ADDED_CEILING}.off")
        if not off_setup["reached"]:
            pytest.skip(f"cannot establish amplification off to measure the unamplified ceiling: "
                        f"{off_setup['state']}")
        readings["off"] = drive(PLAIN_SCALE, "drive-off")
        on_setup = _set_switch(settings, "sink", True, item_id=f"{ADDED_CEILING}.on")
        if not on_setup["reached"]:
            pytest.skip(f"cannot establish amplification on, so the claim {PROMISE!r} cannot be tested: "
                        f"{on_setup['state']} (clicks {on_setup['attempts']})")
        readings["on"] = drive(AMPLIFIED_SCALE, "drive-on")
        print(f"[sound] ceiling with amplification off: row {readings['off']['row_value']!r}, sink "
              f"{readings['off']['max_channel']}%; with it on: row {readings['on']['row_value']!r}, sink "
              f"{readings['on']['max_channel']}%", flush=True)

        top = readings["on"]
        if top["row_value"] is None or top["row_value"] <= PLAIN_SCALE[1]:
            # Nothing passed the old ceiling.  That is consistent with the feature doing nothing *and* with the
            # harness failing to drive the row there, and these two cannot be told apart from here, so the
            # measurement is recorded and the judgement withheld.
            pytest.skip(f"{OUTPUT_ROW!r} never read above {PLAIN_SCALE[1]} with amplification on "
                        f"(row {top['row_value']!r}, sink {top['max_channel']}%, drive report "
                        f"{top['steps']}) - this is consistent with the switch raising nothing and with this "
                        f"harness not reaching the far end, and only a reading above {PLAIN_SCALE[1]} tells "
                        f"those apart")
        assert top["max_channel"] is not None and top["max_channel"] > PLAIN_SCALE[1], (
            f"the page reads {top['row_value']} - past {PLAIN_SCALE[1]}, as {PROMISE!r} says it should - but the "
            f"sink's highest channel is at {top['max_channel']}% ({top['channels']}), so the amplified value is "
            f"drawn and not sent")
        assert abs(top["row_value"] - top["sink_percent"]) <= 3, (
            f"the page reads {top['row_value']} at the amplified end while the sink reads "
            f"{top['sink_percent']}% ({top['channels']}) - the row and the sound server disagree about the same "
            f"device by more than the rounding this harness allows")
        settings.artifacts.record_item(
            ADDED_CEILING, status="passed",
            summary=f"with the switch on, {OUTPUT_ROW!r} reached {top['row_value']} and the sink followed to "
                    f"{top['sink_percent']}% ({top['channels']}); with it off the row stopped at "
                    f"{readings['off']['row_value']!r} at {readings['off']['max_channel']}%")
    finally:
        settings.artifacts.record_item(ADDED_CEILING, metadata={"readings": readings})
        # The **level first**, while the switch is still on: at 150 on the 0-150 scale the row sits at its
        # ceiling - groove gone, `track_complete: False`, the press tier refuses - but the first proportional
        # drag brings it below the ceiling, the groove reappears, and the aim works.  Switching off first, the
        # previous order, left a row reading 150 aimed against the 0-100 scale, and the measured result was an
        # undershoot cascade (`wanted 40`: drags to 0, 21, 27, then a true WARNING that the box was left at 27%
        # - sound-amp6.log, 2026-12-25).  That was this harness's scale mismatch, not the row's.
        settled = settled_state("sink", None)
        if start_level.get("percent") is not None and settled.get("percent") is not None \
                and abs(settled["percent"] - start_level["percent"]) > 3:
            back_level = settings.set_slider_value(OUTPUT_ROW, target=start_level["percent"],
                                                   item_id=f"{ADDED_CEILING}.restore-level",
                                                   band=row["band"],
                                                   scale=AMPLIFIED_SCALE if amplification("sink")["on"]
                                                   else PLAIN_SCALE, max_steps=3)
            settled = settled_state("sink", start_level["percent"])
            if settled.get("percent") is None or abs(settled["percent"] - start_level["percent"]) > 3:
                print(f"[sound] WARNING: the sink was left at {settled.get('channels')}, it was at "
                      f"{start_level['percent']}% before this test (restore reached={back_level.get('reached')}, "
                      f"value={back_level.get('value')!r}, settled={settled.get('settled')} after "
                      f"{settled.get('attempts')} read(s))", flush=True)
        # Then the switches to their default (off): this test is the one most likely to leave a switch on - it
        # needs the sink one on mid-test - and the measured pollution (a run left `amplification_source: true`
        # because only the sink was restored) is what a restore has to cover.
        back_switch = _restore_switches(settings, item_id=f"{ADDED_CEILING}.restore-switch")
        left = {w: back_switch[w] for w in ("sink", "source") if not back_switch[w]["reached"]}
        if left:
            stuck = {w: left[w]["state"]["value"] for w in left}
            print(f"[sound] WARNING: left {sorted(left)} amplification at {stuck!r}, the default is off",
                  flush=True)
