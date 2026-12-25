#!/usr/bin/env python3
"""What does the Sound page actually offer, and what does each control's witness say right now?

Four of the checklist's items are sound items and all of them are **drags**:

    - output and input volume sliders work independently
    - output balance works and is not reset by the volume slider
    - the volume slider in the top panel matches the one in settings   (the applet's own bug is a
      different repository's; only the settings half is in scope here)
    - mute affects the appropriate output/input

The drag verb is proven now (item 17, and the Panel sliders on 2026-12-24), and the witness for every one of
these already exists on the box: `wpctl`.  What has never been measured is the page itself - which rows it
draws, which of them are sliders, where their handles are, and what `wpctl` says about the sink and source
before anything is touched.  Writing tests for a page that has not been read is how row labels get invented,
so this probe reads first and changes nothing:

    1. the witnesses, before: `wpctl status`, the sink's and source's volume and mute state;
    2. the page's words, and its rows that carry an opening marker (`>`), which is how a row that opens a
       list is told from a row that is a control;
    3. for each control-ish word, the slider machinery's own answer - the band it finds, the number the row
       prints (OCR first, model second), and the groove's pixels - because a slider with no readable handle
       is a locator gap and must be reported as one;
    4. the config snapshot, twice, to prove the probe disturbed nothing.

| verdict | meaning |
| --- | --- |
| `sliders found` | these rows can be driven, and the tests to write are named by the words below |
| `no slider found` | the page's controls are not sliders, or not readable - the words printed here show which |
| `no witness` | `wpctl` does not answer on this box, and no sound item can be asserted until it does |

Run: ``.venv/bin/python probes/sound_rows.py``
"""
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
WITNESSES = (
    "wpctl status 2>&1 | head -30",
    "wpctl get-volume @DEFAULT_AUDIO_SINK@ 2>&1",
    "wpctl get-volume @DEFAULT_AUDIO_SOURCE@ 2>&1",
    "wpctl inspect @DEFAULT_AUDIO_SINK@ 2>&1 | grep -iE 'channel|volume|balance|muted' | head -8",
)


def main() -> int:
    artifacts = RunArtifacts.create("/tmp/opencode/sound-rows-runs",
                                    metadata={"probe": "sound_rows"})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    workflow.close_settings(item_id=ITEM)

    print("=== witnesses before anything is opened ===", flush=True)
    for command in WITNESSES:
        answer = run_witness(command)
        print(f"  $ {command}\n    {answer['answer'] or '(no output)'} rc={answer['returncode']}",
              flush=True)
        if command.startswith("wpctl") and answer["returncode"] not in (0, 1):
            print("  NOTE: wpctl is not answering on this box", flush=True)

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
        print(f"\nVERDICT: {'sliders found - ' + str(found) + ' row(s) the slider machinery can drive' if found else 'no slider found'}",
              flush=True)
        return 0
    finally:
        workflow.close_settings(item_id=ITEM)
        config_after = {root: snapshot_config(root) for root in (CONFIG_ROOT, STATE_ROOT)}
        changed = {str(root): sorted(key for key in set(config_before[root]) | set(config_after[root])
                                     if config_before[root].get(key) != config_after[root].get(key))
                   for root in (CONFIG_ROOT, STATE_ROOT)}
        if any(changed.values()):
            print(f"WARNING: this probe changed config without actuating anything: {changed}", flush=True)
        else:
            print("config unchanged by this probe (snapshot identical)", flush=True)
        artifacts.finalize(status="passed")
        print(f"  bundle: {artifacts.run_dir}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
