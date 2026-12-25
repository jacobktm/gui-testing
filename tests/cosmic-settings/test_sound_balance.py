"""The Sound page's Balance row: the disc it draws and the channels it sends, asked separately.

The checklist's item (``docs/cosmic-settings-checklist.md``, Sound section):

    | output balance works and is not reset by the volume slider | drag balance, then volume |
    | `pactl list sinks` Balance / per-channel volume |

That is **two claims** - the row works, and a later volume drag preserves what it set - so they are two tests,
and a failure names the half that broke.

The page was read by probe before a line of this file was written (``probes/sound_rows.py --balance``,
``~/logs/sound-bal1.log``, 2026-12-25), and every choice below is one of its measurements:

* the track is measurable and complete: fill ``[1187, 390, 94, 24]`` joined to groove ``[1281, 390, 73, 24]``,
  giving track ``[1187, 390, 167, 24]`` with the disc centred at ratio 0.497;
* pressing a **fraction of that track** puts the disc where the press landed - 0.3 -> ratio 0.293,
  0.7 -> 0.689, 0.5 -> 0.491 - so the control answers;
* and the sound server answers with it, per channel: pressing left dropped the **right** channel 37 -> 31 while
  the left stayed at 37, pressing right moved the asymmetry to the other side, and the middle press made the
  channels equal again - the product changes, and the loudest channel never moved (37 stayed the peak through
  all three presses), which is what separates a balance actuation from a volume one;
* the row prints **no number** (the enlarged crop answered ``ANSWER: NONE``, the words are
  ``Balance Left … Right``), so ``set_slider_value`` has no target to aim and the aim is a fraction of the
  measured track - ``settings.press_slider_fraction``;
* and the witness is **per-channel percents, not the ``Balance:`` line**: on this server that line is not
  printed, and ``balance`` parsed ``None`` while the channels moved (see ``harness/cosmic/audio.py``).

A track that cannot be measured complete is a skip with the pixel evidence, never a product fault - the press
refusal says this harness could not see both ends of the row.  The box is left centred and at its starting
level; restores warn rather than assert, as everywhere in this suite.
"""
from __future__ import annotations

import pytest

from harness.cosmic.audio import settled_state

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ADDED_WORKS = "added.sound_balance_works"
ADDED_KEPT = "added.sound_balance_after_volume"

BALANCE_ROW = "Balance"
OUTPUT_ROW = "Output volume"
SCALE = (0, 100)

LEFT, RIGHT = "front-left", "front-right"
#: the smallest channel-percent gap this harness calls "the server moved".  pactl rounds percents to integers,
#: and the measured balance move was 6 points (37 -> 31), so this sits far above rounding noise and far below
#: the signal.
MOVED = 3


def _channels(state: dict) -> dict:
    return {name: channel["percent"] for name, channel in (state.get("channels") or {}).items()}


def _centred(channels: dict) -> bool:
    return abs(channels.get(LEFT, 0) - channels.get(RIGHT, 0)) <= 1


def _stereo_or_skip(state: dict, item: str) -> dict:
    channels = _channels(state)
    if LEFT not in channels or RIGHT not in channels:
        pytest.skip(f"{item}: the balance item is a claim about two named channels and the sound server "
                    f"answered {state!r} - this harness cannot read the device the row addresses, which is "
                    f"a witness gap here, not the row's verdict")
    return channels


def test_the_balance_row_moves_the_disc_and_the_channels(settings, sound_page):
    """Left, right, centre: each press is checked against the disc it draws, then against the channels it sends.

    The two questions stay separate on purpose (the probe's framing, and the reason a slider that only draws
    gets caught): the disc is the control, the channels are the product, and a press can satisfy one and not
    the other.
    """
    start = settled_state("sink", None)
    start_channels = _stereo_or_skip(start, ADDED_WORKS)
    readings: dict = {"start": start_channels}

    # The precondition is established, not assumed: direction is what this test asserts, and direction only
    # means anything from a known centre.  A box already centred pays nothing for this.
    if not _centred(start_channels):
        pre = settings.press_slider_fraction(BALANCE_ROW, 0.5, item_id=f"{ADDED_WORKS}.precondition")
        if not pre["found"]:
            pytest.skip(f"the row is not centred to begin with and could not be centred first: {pre.get('note')}")
        start = settled_state("sink", None, until=lambda s: _centred(_channels(s)))
        if not start["settled"]:
            pytest.skip(f"the middle press did not centre the channels (read {_channels(start)}) - with no "
                        f"centred baseline, 'which side did it lean' has nothing to lean from")
        start_channels = _channels(start)
        readings["precondition"] = start_channels

    # Not an assertion - a record.  The row prints no number (probe: ANSWER: NONE), so nothing here can aim
    # at one; if a future page starts printing one, this line shows it in the bundle.
    readings["row_value"] = settings.slider_value(BALANCE_ROW, item_id=f"{ADDED_WORKS}.row-value").get("value")

    try:
        for direction, fraction in (("left", 0.3), ("right", 0.7)):
            aim_at = settled_state("sink", None)
            before = _channels(aim_at)
            press = settings.press_slider_fraction(BALANCE_ROW, fraction, item_id=f"{ADDED_WORKS}.{direction}")
            if not press["found"]:
                pytest.skip(f"the balance track could not be pressed at fraction {fraction}: {press.get('note')} "
                            f"- this harness could not measure both ends of the row, which is a reading gap")
            # **The control first**: the disc has to move toward the side that was pressed.
            disc_x, ratio = press["disc_x"], press["ratio"]
            assert all(v is not None for v in (*disc_x, *ratio)), (
                f"the {direction} press at {press['aim']} returned no usable disc or ratio ({press!r}) - the "
                f"pixels describe a track but no handle, so nothing further can be judged")
            toward = (disc_x[1] < disc_x[0] - 2) if fraction < 0.5 else (disc_x[1] > disc_x[0] + 2)
            assert toward, (
                f"pressing the balance track at fraction {fraction} (x {press['aim'][0]}) left the disc at "
                f"x {disc_x[1]}, it was at x {disc_x[0]} (ratio {ratio[0]} -> {ratio[1]}): the row drew no "
                f"movement where the press landed - the control, before any claim about sound")
            # **Then the product**: the server, re-read until the asymmetry is there, in the pressed direction.
            leans = (lambda s: _channels(s).get(LEFT, 0) - _channels(s).get(RIGHT, 0) >= MOVED) if fraction < 0.5 \
                else (lambda s: _channels(s).get(RIGHT, 0) - _channels(s).get(LEFT, 0) >= MOVED)
            after_state = settled_state("sink", None, until=leans)
            after = _channels(after_state)
            readings[f"{direction}"] = {"before": before, "after": after, "settled": after_state["settled"],
                                        "attempts": after_state["attempts"], "aim": press["aim"],
                                        "disc_x": disc_x, "ratio": ratio}
            assert after_state["settled"], (
                f"the {direction} press visibly moved the disc (x {disc_x[0]} -> {disc_x[1]}, ratio "
                f"{ratio[0]} -> {ratio[1]}) but the channels stayed {after}, expected them to lean {direction} "
                f"by >= {MOVED} - the control draws and nothing is sent, which is the failure this split exists "
                f"to catch")
            assert abs(max(after.values()) - max(before.values())) <= 1, (
                f"the {direction} press changed the loudest channel from {max(before.values())}% to "
                f"{max(after.values())}% ({before} -> {after}) - balance redistributes between the channels, "
                f"and moving the peak is acting as the volume slider, which the volume test owns")
        # The middle of the track is the end of the cycle, and it doubles as the restore: from either lean,
        # one press at 0.5 must bring the channels back together.  This failed in no probe; if it fails here,
        # it is the row's own midpoint not meaning anything, which is a product answer.
        # (The first version of this block *asserted* the centre and never **pressed** it - the loop ends at
        # 0.7, the channels lean right, and the wait for centring timed out on a press that did not exist:
        # `left the channels at {'front-left': 34, 'front-right': 40}`, sound-bal2.log, 2026-12-25.  The
        # failure blamed the row for an actuation of mine that was never sent.  The `finally` restore, which
        # does press, then put the box back at 40/40 centered - the restore machinery earning its keep while
        # the test above it was wrong.)
        centre = settings.press_slider_fraction(BALANCE_ROW, 0.5, item_id=f"{ADDED_WORKS}.centre")
        if not centre["found"]:
            pytest.skip(f"the middle of the balance track could not be pressed: {centre.get('note')}")
        readings["centre-press"] = {"aim": centre["aim"], "disc_x": centre["disc_x"], "ratio": centre["ratio"]}
        back = settled_state("sink", None, until=lambda s: _centred(_channels(s)))
        readings["centre"] = {"after": _channels(back), "settled": back["settled"], "attempts": back["attempts"]}
        assert back["settled"], (
            f"after pressing left and right, the middle of the track left the channels at {_channels(back)} - "
            f"a balance slider whose centre is not centre is not a balance slider")
    finally:
        settings.artifacts.record_item(ADDED_WORKS, summary=f"readings: {readings}",
                                       metadata={"readings": readings})
        left = settled_state("sink", None)
        left_channels = _channels(left)
        if not _centred(left_channels):
            again = settings.press_slider_fraction(BALANCE_ROW, 0.5, item_id=f"{ADDED_WORKS}.restore")
            left = settled_state("sink", None, until=lambda s: _centred(_channels(s)))
            left_channels = _channels(left)
            if not _centred(left_channels) and again["found"]:
                print(f"[sound] WARNING: the balance was left at {left_channels}, the presses started at "
                      f"{start_channels}", flush=True)
        if left_channels and abs(max(left_channels.values()) - max(start_channels.values())) > 1:
            print(f"[sound] WARNING: the balance presses left the peak channel at "
                  f"{max(left_channels.values())}%, it started at {max(start_channels.values())}% - the volume "
                  f"row needs putting back (start channels {start_channels})", flush=True)


def test_a_volume_drag_does_not_reset_the_balance(settings, sound_page):
    """The item's second half, and the harder one: put the balance off-centre, move the volume, look again.

    The volume drag is aimed at a **number** (`set_slider_value`), because the volume row prints one - the
    balance half is aimed by fraction, because that row prints none - which is also why these two rows need
    two different aims on the same page.
    """
    row = settings.slider_row(OUTPUT_ROW, item_id=f"{ADDED_KEPT}.row")
    if not row["found"]:
        pytest.skip(f"the {OUTPUT_ROW!r} row could not be located to drag it: {row.get('note')}; "
                    f"words: {row.get('words')}")
    if row["value"] is None or not SCALE[0] <= row["value"] <= SCALE[1]:
        pytest.skip(f"the {OUTPUT_ROW!r} row has no usable number inside the {SCALE[0]}-{SCALE[1]} this "
                    f"harness measured (read {row['value']!r}, note {row.get('note')!r}) - the volume half of "
                    f"this item would be a blind aim, which is this harness's reading gap")
    start = settled_state("sink", None)
    start_channels = _stereo_or_skip(start, ADDED_KEPT)
    readings: dict = {"start": start_channels, "row_value": row["value"]}
    target = row["value"] + 10 if row["value"] + 10 <= SCALE[1] else row["value"] - 10

    try:
        # Precondition: the balance is *witnessed* off-centre before anything can preserve it.  Whether the
        # balance row works at all is the other test's verdict; this one only needs the state established,
        # so a precondition that will not hold is a skip, not a second verdict.
        if _centred(start_channels):
            press = settings.press_slider_fraction(BALANCE_ROW, 0.3, item_id=f"{ADDED_KEPT}.off-centre")
            if not press["found"]:
                pytest.skip(f"could not put the balance off-centre to test preservation: {press.get('note')}")
            off = settled_state("sink", None,
                                until=lambda s: _channels(s).get(LEFT, 0) - _channels(s).get(RIGHT, 0) >= MOVED)
            if not off["settled"]:
                pytest.skip(f"the balance could not be established off-centre (read {_channels(off)}) - "
                            f"preservation cannot be tested without the thing to preserve")
        readings["off-centre"] = _channels(settled_state("sink", None))

        moved = settings.set_slider_value(OUTPUT_ROW, target=target, item_id=f"{ADDED_KEPT}.volume",
                                          band=row["band"], scale=SCALE, max_steps=3)
        readings["volume"] = {"target": target, "reached": moved.get("reached"), "value": moved.get("value")}
        # "did the volume move" is checked on the **loud channel moving toward the target**, not on the mean
        # percent settled_state would otherwise compare: with the balance leaning, the mean legitimately differs
        # from the row's number (a row at 50 over channels 50/44 means 47), and a tolerance wide enough for
        # that would be too wide to notice the drag not landing.
        direction_sign = 1 if target > row["value"] else -1
        off_channels = readings["off-centre"]
        after_state = settled_state("sink", None, until=lambda s: direction_sign
                                    * (_channels(s).get(LEFT, 0) - off_channels.get(LEFT, 0)) >= MOVED)
        after = _channels(after_state)
        readings["after-volume"] = {"channels": after, "settled": after_state["settled"]}
        if not after_state["settled"]:
            pytest.skip(f"the volume drag did not land (target {target}, channels {after}) - the row's own "
                        f"verdict belongs to test_sound_volume.py, and with no volume move there is nothing "
                        f"here that could have reset anything")
        assert after[LEFT] - after[RIGHT] >= MOVED, (
            f"the volume slider reset the balance: it was witnessed leaning left by >= {MOVED} "
            f"({readings['off-centre']}) and after the drag to {target} the channels are {after}.  The "
            f"checklist's claim is 'and is not reset by the volume slider', and this is exactly that half")
    finally:
        settings.artifacts.record_item(ADDED_KEPT, summary=f"readings: {readings}",
                                       metadata={"readings": readings})
        # Back the way the checklist says the two rows interleave does **not** mean restoring in any order:
        # the level first, on the plain scale this run measured, then the centre press - both rows here sit
        # in the plain 0-100 state, so unlike the amplification file there is no scale flip to order around.
        settled = settled_state("sink", None)
        if settled.get("percent") is not None and start.get("percent") is not None \
                and abs(settled["percent"] - start["percent"]) > 3:
            back = settings.set_slider_value(OUTPUT_ROW, target=row["value"], item_id=f"{ADDED_KEPT}.restore-level",
                                             band=row["band"], scale=SCALE, max_steps=3)
            # Compared against the **starting** reading, percent-to-percent: both were read the same way from
            # the same kind of state, while `row["value"]` is the page's number, which a leaning balance is
            # entitled to disagree with (see the aim check above).
            settled = settled_state("sink", None)
            if settled.get("percent") is None or abs(settled["percent"] - start["percent"]) > 3:
                print(f"[sound] WARNING: the sink was left at {_channels(settled)}, it started at "
                      f"{start_channels} (restore reached={back.get('reached')}, value={back.get('value')!r})",
                      flush=True)
        if not _centred(_channels(settled)):
            centre = settings.press_slider_fraction(BALANCE_ROW, 0.5, item_id=f"{ADDED_KEPT}.restore-centre")
            back_centred = settled_state("sink", None, until=lambda s: _centred(_channels(s)))
            if not back_centred["settled"] and centre["found"]:
                print(f"[sound] WARNING: the balance was left at {_channels(back_centred)}; this test started "
                      f"from channels {start_channels}", flush=True)
