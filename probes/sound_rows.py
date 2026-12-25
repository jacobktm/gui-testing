#!/usr/bin/env python3
"""What does the Sound page actually offer, and what does each control's witness say right now?

Seven of the checklist's items are sound items (`docs/cosmic-settings-checklist.md`, Sound section):

    | output and input volume sliders work independently | drag each slider |
    | output balance works and is not reset by the volume slider | drag balance, then volume |
    | amplification toggles work | toggle amplification |
    | device profiles change and reflect on the main Sound page | profile control -> another profile |
    | applications using sound appear on the Applications sub-page | start a stream, open the sub-page |
    | application volume/mute affects only the selected stream | set that stream's slider |
    | closing a playback stream removes it from the sub-page | let the stream end |

Three of them are sliders, two are switches and two are a sub-page with a live stream in it.  The drag verb is
proven now (item 17, and the Panel sliders on 2026-12-24), and the witnesses already exist on the box.  What had
never been measured is the page itself - which rows it draws, which of them are sliders, where their handles are,
what the sound server says before anything is touched.  Writing tests for a page that has not been read is how
row labels get invented, so this probe reads first:

    1. the witnesses, before: `wpctl status`, and `pactl`'s sink and source blocks;
    2. the page's words, and its rows that carry an opening marker (`>`), which is how a row that opens a
       list is told from a row that is a control;
    3. for each control-ish word, the slider machinery's own answer - the band it finds, the number the row
       prints (OCR first, model second), and the groove's pixels - because a slider with no readable handle
       is a locator gap and must be reported as one;
    4. `--toggle WORD` on a switch row: click the label, click the row's right end, and report which one the
       sound server and the store say actually acted - plus a second click to put it back;
    5. the config snapshot, twice, to prove a read-only run disturbed nothing.

Why both sound servers are asked: `wpctl` is what the checklist's table predicted, and it answers one number per
device (`Volume: 0.40`) plus `audio.channels = "2"` and nothing else channel-shaped.  `pactl list sinks` on the
same box answers `Volume: front-left: 26214 / 40% / -23.88 dB, front-right: …`, `Mute: no` and
`Base Volume: 65536 / 100% / 0.00 dB` - so per-channel volume (the **balance** item), mute, and base volume (the
**amplification** item) are all witnessed there.  A box where `pactl` is absent is a box where those items cannot
be asserted, and saying so is this probe's job.

| verdict | meaning |
| --- | --- |
| `sliders found` | these rows can be driven, and the tests to write are named by the words below |
| `no slider found` | the page's controls are not sliders, or not readable - the words printed here show which |
| `no witness` | neither sound server answers on this box, and no sound item can be asserted until one does |

Run: ``.venv/bin/python probes/sound_rows.py`` (read-only), or
``.venv/bin/python probes/sound_rows.py --toggle Amplification`` to measure a switch row's actuation.
"""
import argparse  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.audio import VOLATILE_WITNESSES, WITNESS_COMMANDS as AUDIO_WITNESSES  # noqa: E402
from harness.cosmic.rows import content_box  # noqa: E402
from harness.cosmic.state import (CONFIG_ROOT, STATE_ROOT, run_witness, snapshot_config)  # noqa: E402
from harness.gui.ocr import OcrUnavailable, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "added.sound_rows"
PAGE = "sound"
#: words that name a control worth probing on this page, from the checklist's own claims.  These are
#: **candidates to look for**, not assertions: whatever the page draws is reported whether or not it matches.
CANDIDATES = ("Volume", "Balance", "Mute", "Output", "Input", "Profile", "Port")
#: what COSMIC draws on a row that opens a list rather than acting (measured on the Date & time page)
OPEN_MARKS = (">", "›", "v")
#: written by navigation itself, so it must not be reported as a change this probe caused
NAVIGATION_KEYS = ("com.system76.CosmicSettings/v1/active_page",)
#: the queries a Sound-page probe should answer before and after every click.  The `wpctl` ones are kept
#: alongside the `pactl` ones on purpose: the checklist predicted `wpctl`, and a probe that prints both is what
#: showed `wpctl inspect` answers only `audio.channels = "2"` while `pactl` answers the per-channel numbers the
#: balance, mute and amplification items need.  The audio module's own list is the part a **test** asserts on.
WITNESSES = (
    "wpctl status 2>&1 | head -30",
    "wpctl get-volume @DEFAULT_AUDIO_SINK@ 2>&1",
    "wpctl get-volume @DEFAULT_AUDIO_SOURCE@ 2>&1",
    "wpctl inspect @DEFAULT_AUDIO_SINK@ 2>&1 | grep -iE 'channel|volume|balance|muted' | head -8",
) + AUDIO_WITNESSES


def _brief(record: dict) -> str:
    """A witness answer on one line, long enough to compare by eye.

    The record's own `answer` field is capped at 200 characters, which is right for a log and too short for
    a `pactl list sinks` block on a box with two sinks - the interesting channels get cut off.
    """
    text = " | ".join(line.strip() for line in (record.get("stdout") or "").splitlines())
    return (text or record.get("answer") or "(no output)")[:420]


def _witness_moved(before: dict, after: dict) -> list[dict]:
    """Which witnesses changed, compared on their full stdout rather than the display field.

    Witnesses in `VOLATILE_WITNESSES` are skipped: a command that lists the session's clients and pids differs
    between any two readings, so it can neither show that a control acted nor that the box came back.
    """
    moved = []
    for command, record in before.items():
        if any(volatile in command for volatile in VOLATILE_WITNESSES):
            continue
        other = after.get(command, {})
        if record.get("stdout") != other.get("stdout"):
            moved.append({"command": command, "before": _brief(record), "after": _brief(other)})
    return moved


def _row_aims(words, box, phrase: str) -> dict[str, tuple[int, int]]:
    """The two candidate points for a switch row, from the words currently on the page."""
    row_words = [word for word in words
                 if word.word.lower() in {token.lower() for token in phrase.split()}]
    if not row_words:
        return {}
    first = min(row_words, key=lambda word: word.box[0])
    line_y = first.box[1]
    return {
        "label": (first.box[0] + 10, line_y + 8),
        "content right edge": (box[0] + box[2] - 12, line_y + 8),
    }


def _toggle(workflow, phrase: str, *, item_id: str, words, box, restore: bool = True) -> None:
    """Find out which point on a switch row the system treats as the switch, by clicking and asking.

    Two candidates, and the probe reports both rather than assuming one:

    * **the label's own centre**, which is what `act()` clicks and what a row that toggles anywhere accepts;
    * **the content area's right edge on that row's line**, because COSMIC right-aligns a switch in the row
      and the label may be a plain label.  The x is the content box's own edge, not a guess from ink: the
      probe never aims at a glyph it cannot name.

    Whichever one moved a witness or wrote a key is clicked a second time to put the box back - **after
    re-reading the page**, because a switch that changes the row's own contents moves the row: measured on the
    Amplification row (24.04, run of 2026-12-25), the first click wrote
    `com.system76.CosmicAudio/v1/amplification_sink` and the second click, at the coordinates that had just
    worked, did not toggle it back.  A probe that leaves the box switched changes the next run's baseline.
    """
    aims = _row_aims(words, box, phrase)
    if not aims:
        print(f"  {phrase!r}: no word on this page matches it, so nothing was clicked", flush=True)
        return
    original = {command: run_witness(command) for command in WITNESSES}
    working: str | None = None
    for name, (aim_x, aim_y) in aims.items():
        before_witnesses = {command: run_witness(command) for command in WITNESSES}
        before_config = {root: snapshot_config(root) for root in (CONFIG_ROOT, STATE_ROOT)}
        clicked = workflow._click_frame(aim_x, aim_y, note=f"toggling {phrase!r} at the {name}",
                                        item_id=f"{item_id}.{name.replace(' ', '-')}")
        after_witnesses = {command: run_witness(command) for command in WITNESSES}
        after_config = {root: snapshot_config(root) for root in (CONFIG_ROOT, STATE_ROOT)}
        moved = _witness_moved(before_witnesses, after_witnesses)
        keys = {str(root): sorted(key for key in set(before_config[root]) | set(after_config[root])
                                 if before_config[root].get(key) != after_config[root].get(key)
                                 and not any(skip in key for skip in NAVIGATION_KEYS))
                for root in (CONFIG_ROOT, STATE_ROOT)}
        print(f"\n  click at the {name} {[aim_x, aim_y]} (reachable={clicked.get('reachable')}): "
              f"{len(moved)} witness(es) moved, keys {keys}", flush=True)
        for change in moved:
            print(f"    $ {change['command']}\n      before {change['before']}\n      after  {change['after']}",
                  flush=True)
        if not clicked.get("reachable"):
            print("    NOTE: the click was refused - no output contains that point", flush=True)
        if moved or any(keys.values()):
            # Stop at the first point that acts.  Trying the other candidate as well would actuate the switch
            # a second time, and the probe would then be reporting the difference between two toggles.
            working = name
            break
    if working is None:
        print(f"\n  VERDICT for {phrase!r}: neither point acted - the switch is somewhere else, or this "
              f"row is not a switch", flush=True)
        return
    if not restore:
        # `--no-restore` exists because a box can start in the switched state, and then "toggle and toggle back"
        # leaves it switched: 10.17.90.120 was found with `amplification_sink: true`, left behind by an earlier
        # probe run whose restore click missed, and what that box needs is **one** click, not two.
        left = _witness_moved(original, after_witnesses)
        print(f"\n  VERDICT for {phrase!r}: the {working} acts, and the click was **not** undone; "
              f"{len(left)} stable witness(es) differ from their starting value", flush=True)
        for command, record in after_witnesses.items():
            if command.startswith("pactl"):
                print(f"    {command} -> {_brief(record)}", flush=True)
        return
    # Second click: put it back.  The row is located again first - the coordinates that just worked are not
    # guaranteed to describe the same row after the row has changed itself.
    frame, _ = workflow._shoot(f"{item_id}.restore-read", "setup", "switch-row-after")
    fresh = aims
    if frame is not None:
        try:
            again = _row_aims(words_in_region(frame, box), box, phrase)
            if again:
                fresh = again
                if list(again.values()) != list(aims.values()):
                    print(f"    NOTE: the row moved after the toggle: {aims} -> {again}", flush=True)
        except OcrUnavailable:
            print("    NOTE: the page could not be re-read, so the restore click uses the old coordinates",
                  flush=True)
    aim_x, aim_y = fresh[working]
    before_witnesses = {command: run_witness(command) for command in WITNESSES}
    workflow._click_frame(aim_x, aim_y, note=f"restoring {phrase!r} at the {working}",
                          item_id=f"{item_id}.restore")
    after_witnesses = {command: run_witness(command) for command in WITNESSES}
    left = _witness_moved(original, after_witnesses)
    print(f"\n  VERDICT for {phrase!r}: the {working} acts.  "
          + ("Every stable witness that moved has come back to its starting value."
             if not left else
             f"WARNING: {len(left)} witness(es) did not come back to their starting value - "
             f"{' ; '.join(change['command'] for change in left)}"), flush=True)
    for command, record in after_witnesses.items():
        if command.startswith("pactl"):
            print(f"    {command} -> {_brief(record)}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Read the Sound page, and optionally actuate one switch row.")
    parser.add_argument("--toggle", metavar="WORD", default=None,
                        help="a row label to click and put back, e.g. Amplification")
    parser.add_argument("--no-restore", action="store_true",
                        help="with --toggle, click once and leave it: for a box already in the switched state")
    args = parser.parse_args()

    artifacts = RunArtifacts.create("/tmp/opencode/sound-rows-runs",
                                    metadata={"probe": "sound_rows", "toggle": args.toggle})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    workflow.close_settings(item_id=ITEM)

    print("=== witnesses before anything is opened ===", flush=True)
    for command in WITNESSES:
        answer = run_witness(command)
        print(f"  $ {command}\n    {_brief(answer)} rc={answer['returncode']}", flush=True)
        if command.startswith(("wpctl", "pactl")) and answer["returncode"] not in (0, 1):
            print("  NOTE: the sound server is not answering on this box", flush=True)

    config_before = {root: snapshot_config(root) for root in (CONFIG_ROOT, STATE_ROOT)}
    try:
        nav = workflow.go_to_page(PAGE, item_id=ITEM)
        print(f"\n=== page {PAGE!r}: {nav.summary} ===", flush=True)
        frame, _ = workflow._shoot(ITEM, "detect", "sound-page")
        if frame is None or not workflow.window:
            print("VERDICT: no frame - nothing on this page could be read", flush=True)
            return 0
        box = content_box(workflow.window)
        try:
            words = words_in_region(frame, box) or []
        except OcrUnavailable as error:
            print(f"VERDICT: no witness - OCR unavailable: {error}", flush=True)
            return 0
        print(f"words ({len(words)}):", flush=True)
        for word in words:
            print(f"  {word.word!r:26} x {word.box[0]:5} y {word.box[1]:5} conf {word.conf:.1f}",
                  flush=True)
        text = " ".join(word.word for word in words)
        print(f"\nrows that open something (a marker among {OPEN_MARKS}):", flush=True)
        lines: dict[int, list] = {}
        for word in words:
            lines.setdefault(word.box[1] // 12, []).append(word)
        for key in sorted(lines):
            row = sorted(lines[key], key=lambda word: word.box[0])
            if any(word.word.strip() in OPEN_MARKS for word in row):
                print(f"  {' '.join(word.word for word in row)!r} aim={[row[-1].box[0], row[-1].box[1]]}",
                      flush=True)

        print("\nslider machinery, per candidate word:", flush=True)
        found = 0
        for candidate in CANDIDATES:
            if candidate.lower() not in text.lower():
                print(f"  {candidate!r}: not a word on this page", flush=True)
                continue
            band = workflow._slider_band(candidate, item_id=f"{ITEM}.{candidate}")
            if not band.get("found"):
                print(f"  {candidate!r}: no row band - {band.get('note')}", flush=True)
                continue
            found += 1
            value = workflow.slider_value(candidate, item_id=f"{ITEM}.{candidate}.value",
                                          band=band["band"])
            track = workflow.slider_read(candidate, item_id=f"{ITEM}.{candidate}.pixels",
                                         band=band["band"], evidence_crop=True)
            print(f"  {candidate!r}: band={band['band']} row={band['row_words']!r} "
                  f"value={value.get('value')!r} by={value.get('by')} "
                  f"handle={track.get('handle')} fill={track.get('fill')} "
                  f"groove={track.get('groove')} ratio={track.get('ratio')}", flush=True)
        if args.toggle:
            print(f"\nswitch row {args.toggle!r}: which point on the row the system treats as the switch:",
                  flush=True)
            _toggle(workflow, args.toggle, item_id=f"{ITEM}.toggle", words=words, box=box,
                    restore=not args.no_restore)
        print(f"\nVERDICT: {'sliders found - ' + str(found) + ' row(s) the slider machinery can drive' if found else 'no slider found'}",
              flush=True)
        return 0
    finally:
        workflow.close_settings(item_id=ITEM)
        config_after = {root: snapshot_config(root) for root in (CONFIG_ROOT, STATE_ROOT)}
        changed = {str(root): sorted(key for key in set(config_before[root]) | set(config_after[root])
                                     if config_before[root].get(key) != config_after[root].get(key)
                                     and not any(skip in key for skip in NAVIGATION_KEYS))
                   for root in (CONFIG_ROOT, STATE_ROOT)}
        if any(changed.values()) and not args.toggle:
            print(f"WARNING: this probe changed config without actuating anything: {changed}", flush=True)
        elif any(changed.values()):
            # This is the diff between the start of the run and its **end**, so a key listed here is a key the box
            # is still holding differently than it did.  Which is good or bad depending on why the run was asked
            # for: a `--toggle` run means to undo itself, and a `--no-restore` run exists precisely to leave the
            # box changed - it is how a box found in the switched state gets one click instead of two.
            state = ("restored by clicking back, so this line is the round trip that did **not** come back"
                     if not args.no_restore else
                     "left as found: --no-restore was asked for, so the switch is now on the other side of "
                     "where this run started")
            print(f"keys still different at the end of this run: {changed}  ({state})", flush=True)
        else:
            print("config unchanged by this probe beyond the page tracker navigation itself writes", flush=True)
        artifacts.finalize(status="passed")
        print(f"  bundle: {artifacts.run_dir}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
