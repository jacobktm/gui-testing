#!/usr/bin/env python3
"""Does the multimodal locator actually find the About page's edit pencil, on this box?

This is the capability probe for `harness.gui.locate`, run against the real row.  It asks the same question
`edit_row` asks - "the icon that lets this row's text be edited" - and prints what each tier of the loop
produced, with the effect of every aim measured:

* OpenCV's candidate set for the band right of the value, and the colour+shape id each candidate carries;
* the model's **raw reply**, and which candidate it resolved to;
* what clicking that aim did to the row's own band (pixels changed, what the band read afterwards, whether
  the page was still About);
* the ink-run centres, as an independent cross-check that costs nothing: the pencil is known to sit at
  x=3303 on 10.17.90.120 (24.04) and x=3624 on 10.17.91.235 (26.04), so a model-picked aim can be scored
  against a measurement instead of against an opinion.

Nothing here edits the hostname and nothing is asserted: the probe's job is to report where the model aimed
and what happened there, and the run's artifacts hold the annotated sheets it was asked from.  The verify
callback always answers "not yet" on purpose, so the loop keeps going and every tier - model, then the
proven ink runs, then the old offset guesses - gets measured in one pass.  Each aim is followed by Escape, and
the page is rebuilt if a click navigated away.

    .venv/bin/python probes/som_affordance_loop.py

Run on the box, in the session environment.  Expect minutes, not seconds: a colour-mark sheet costs 47-274 s
per pick (measured, `~/ui_detect_eval/RESULTS.md` #17-#18), and each model call's wall time is printed.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.rows import content_box, crop_box  # noqa: E402
from harness.cosmic.state import run_witness  # noqa: E402
from harness.dotool import key  # noqa: E402
from harness.gui.framediff import changed  # noqa: E402
from harness.gui.locate import locate  # noqa: E402
from harness.gui.ocr import find_phrase, ocr_line, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "probe.som_affordance"
ROW = "Device name"
PAGE_GUARD = "Hardware model"
#: Where the pencil actually is, as measured from the annotated sheet this probe produces - not from ink runs,
#: which were wrong here.  On 10.17.91.235 (26.04) the ink runs at x=3620-3657 are the row's **value text**
#: `pop-os`; the pencil is the box at x=3829-3846 (centre 3837), which is visible in the crop and is what the
#: model named.  On 10.17.90.120 (24.04) the pencil is at x=3295-3312 (centre 3303) and the value text sits to
#: its left, which is why the old figure happened to be right there.
KNOWN_PENCIL_X = {"10.17.90.120": 3303, "10.17.91.235": 3837}


def main() -> int:
    # An artifact store, because the annotated sheets and the model's raw replies are the whole result of
    # this probe: printed numbers say where it aimed, the bundle shows what the model was shown.
    artifacts = RunArtifacts.create("/tmp/opencode/som-probe-runs",
                                    metadata={"probe": "som_affordance_loop"})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    if not workflow.open_settings(item_id=ITEM).success:
        print("SETUP: settings window did not open", flush=True)
        return 1
    nav = workflow.go_to_page("system", item_id=ITEM)
    print(f"PAGE system: {nav.success} {nav.summary}", flush=True)
    sub = workflow.open_subpage("About", item_id=ITEM)
    print(f"SUBPAGE About: {sub.success} {sub.summary}", flush=True)
    if not sub.success:
        return 1

    found = workflow._find_row(ROW, item_id=ITEM)
    if not found:
        print(f"ROW {ROW!r} not readable, so there is nothing to locate", flush=True)
        return 1
    frame, box, words = found
    label_word = min(words, key=lambda word: word.box[0])
    value_word = max(words, key=lambda word: word.box[0] + word.box[2])
    y = label_word.box[1] + label_word.box[3] // 2
    right_edge = box[0] + box[2]
    band = [label_word.box[0], label_word.box[1] - 12, right_edge - label_word.box[0], 36]
    scan = [value_word.box[0] + value_word.box[2] + 8, y - 14,
            right_edge - (value_word.box[0] + value_word.box[2] + 8), 28]
    print(f"ROW words={[word.word for word in words]}", flush=True)
    print(f"BAND {band}\nSCAN {scan}", flush=True)

    runs = workflow._ink_runs(workflow._shoot(ITEM, "verify", "ink-cross-check")[0], scan)
    print("INK RUNS (independent cross-check):", flush=True)
    for run in runs:
        print(f"  x={run['left']}-{run['right']} centre={run['x']} ink_columns={run['ink_columns']}",
              flush=True)

    def aim_effect(x: int, aim_y: int) -> tuple[bool, dict]:
        """Click, measure the row's band, and undo.  Always answers "not yet" so every tier gets measured."""
        before = workflow._shoot(ITEM, "verify", "aim-before")[0]
        workflow._click_frame(x, aim_y, note=f"probe aim x={x}", item_id=ITEM)
        time.sleep(1.2)
        after, _ = workflow._shoot(ITEM, "verify", "aim-after")
        crop_before = crop_box(before, band) if before is not None else None
        crop_after = crop_box(after, band) if after is not None else None
        pixels = (changed(crop_before, crop_after)[0]
                  if crop_before is not None and crop_after is not None and crop_after.size else 0)
        reads = ocr_line(crop_after, [0, 0, band[2], band[3]]) if crop_after is not None else ""
        guard_box = content_box(workflow.window)
        guard = bool(find_phrase(words_in_region(after, guard_box), PAGE_GUARD, region=guard_box))
        print(f"  AIM x={x} y={aim_y}: band changed {pixels}px, reads {reads!r}, page_ok={guard}",
              flush=True)
        key("escape")
        time.sleep(0.8)
        if not guard:
            print("    the click navigated away; rebuilding the page", flush=True)
            workflow.go_to_page("system", item_id=ITEM)
            workflow.open_subpage("About", item_id=ITEM)
        refreshed = workflow._find_row(ROW, item_id=ITEM)
        detail = {"band_pixels": int(pixels), "row_reads": reads, "page_ok": guard}
        if not refreshed:
            detail["row_lost"] = True
            print("    the row is no longer readable after this aim", flush=True)
        return False, detail

    started = time.time()
    where = locate(
        frame, "",
        "the icon that lets this row's text be edited, on this row, just to the right of its value",
        region=scan,
        verify=aim_effect,
        fallback=[(f"icon ink at x={run['left']}-{run['right']}", run["x"], y) for run in runs],
        artifacts=artifacts,
        item_id=ITEM,
        phase="verify",
        step="probe-affordance",
        max_model_calls=2,
        max_rounds=2,
        extra_context="The row reads: " + " ".join(word.word for word in words)
                      + ". An edit affordance here is a small outline icon (a pencil), not a word.\n",
    )
    print(f"\nLOOP took {time.time() - started:.1f}s, model calls: {where['model_calls']}", flush=True)
    for entry in where["rounds"]:
        # A fallback entry records an aim, not a fresh candidate set, so every field is read with a default.
        print(f"\n--- round {entry.get('round')} fallback={entry.get('fallback')} "
              f"region={entry.get('region')} candidates={len(entry.get('candidates', []))} "
              f"ocr_named={entry.get('ocr_named')}", flush=True)
        for candidate in entry.get("candidates", []):
            print(f"    {candidate['id']!r} at x={candidate['x']} y={candidate['y']} "
                  f"box={candidate['box']} near={candidate['near_words']}", flush=True)
        for field in ("reply", "model_note", "anchors", "anchor_ocr", "aim", "source", "verify",
                      "fallback"):
            if field in entry:
                print(f"    {field}: {entry[field]}", flush=True)

    chosen = [entry["aim"] for entry in where["rounds"] if entry.get("source") == "model"]
    print(f"\nMODEL AIM(S): {chosen}", flush=True)
    print(f"LOOP RESULT: aim={where['aim']} source={where['source']} note={where['note']}", flush=True)
    known = next((x for host, x in KNOWN_PENCIL_X.items() if host in str(run_witness("hostname -I")["answer"])),
                 None)
    if chosen and known:
        offset = abs(chosen[0][0] - known)
        print(f"SCORE: model aimed {offset}px from the measured pencil at x={known} "
              f"({'on the icon' if offset <= 24 else 'not on the icon'})", flush=True)
    elif chosen:
        print("SCORE: could not identify this box, so no measured pencil to compare against", flush=True)

    closed = workflow.close_settings(item_id=ITEM)
    print(f"CLOSED settings: {closed.success} {closed.summary}", flush=True)
    return 0 if chosen else 2


if __name__ == "__main__":
    raise SystemExit(main())
