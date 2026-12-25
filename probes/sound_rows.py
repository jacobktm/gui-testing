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
WITNESSES = (
    "wpctl status 2>&1 | head -30",
    "wpctl get-volume @DEFAULT_AUDIO_SINK@ 2>&1",
    "wpctl get-volume @DEFAULT_AUDIO_SOURCE@ 2>&1",
    "wpctl inspect @DEFAULT_AUDIO_SINK@ 2>&1 | grep -iE 'channel|volume|balance|muted' | head -8",
    "pactl get-default-sink 2>&1",
    "pactl get-default-source 2>&1",
    "pactl list sinks 2>&1 | grep -iE 'Name:|Volume:|Balance:|Mute:|Base Volume:' | head -16",
    "pactl list sources 2>&1 | grep -iE 'Name:|Volume:|Balance:|Mute:' | head -10",
)


def _brief(record: dict) -> str:
    """A witness answer on one line, long enough to compare by eye.

    The record's own `answer` field is capped at 200 characters, which is right for a log and too short for
    a `pactl list sinks` block on a box with two sinks - the interesting channels get cut off.
    """
    text = " | ".join(line.strip() for line in (record.get("stdout") or "").splitlines())
    return (text or record.get("answer") or "(no output)")[:420]


def _witness_moved(before: dict, after: dict) -> list[dict]:
    """Which witnesses changed, compared on their full stdout rather than the display field."""
    moved = []
    for command, record in before.items():
        other = after.get(command, {})
        if record.get("stdout") != other.get("stdout"):
            moved.append({"command": command, "before": _brief(record), "after": _brief(other)})
    return moved


def _toggle(workflow, phrase: str, *, item_id: str, words, box) -> None:
    """Find out which point on a switch row the system treats as the switch, by clicking and asking.

    Two candidates, and the probe reports both rather than assuming one:

    * **the label's own centre**, which is what `act()` clicks and what a row that toggles anywhere accepts;
    * **the content area's right edge on that row's line**, because COSMIC right-aligns a switch in the row
      and the label may be a plain label.  The x is the content box's own edge, not a guess from ink: the
      probe never aims at a glyph it cannot name.

    Whichever one moved a witness or wrote a key is clicked a second time to put the box back, and the
    restore's witnesses are printed too - a probe that leaves the box switched is a probe that changes the
    next run's baseline.
    """
    row_words = [word for word in words
                 if word.word.lower() in {token.lower() for token in phrase.split()}]
    if not row_words:
        print(f"  {phrase!r}: no word on this page matches it, so nothing was clicked", flush=True)
        return
    first = min(row_words, key=lambda word: word.box[0])
    line_y = first.box[1]
    original = {command: run_witness(command) for command in WITNESSES}
    aims = {
        "label": (first.box[0] + 10, line_y + 8),
        "content right edge": (box[0] + box[2] - 12, line_y + 8),
    }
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
    # Second click: put it back, and report the witnesses that came back with it.
    aim_x, aim_y = aims[working]
    before_witnesses = {command: run_witness(command) for command in WITNESSES}
    workflow._click_frame(aim_x, aim_y, note=f"restoring {phrase!r} at the {working}",
                          item_id=f"{item_id}.restore")
    after_witnesses = {command: run_witness(command) for command in WITNESSES}
    left = _witness_moved(original, after_witnesses)
    print(f"\n  VERDICT for {phrase!r}: the {working} acts.  "
          + ("The box is back where it started: the same point restored every witness that moved."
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
            _toggle(workflow, args.toggle, item_id=f"{ITEM}.toggle", words=words, box=box)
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
            print(f"keys this toggle run left behind (a deliberate actuation, restored by clicking back): "
                  f"{changed}", flush=True)
        else:
            print("config unchanged by this probe beyond the page tracker navigation itself writes", flush=True)
        artifacts.finalize(status="passed")
        print(f"  bundle: {artifacts.run_dir}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
