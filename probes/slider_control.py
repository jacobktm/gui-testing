#!/usr/bin/env python3
"""How this harness handles a control whose state is a position rather than a name - **and whether that
control does what its label says.**

The Panel page of COSMIC Settings draws two sliders: a size row that reads `Size smal Large` and an opacity
row that reads `100`.  Nothing on COSMIC names the handle (there is no accessibility tree, and OCR reads the
labels but never the disc), so the work is split the way the rest of this harness splits it:

| part | who does it | why |
| --- | --- | --- |
| the **row** | OCR | these rows carry words (`Size`, `smal`, `Large`, `100`) |
| the **handle** | the multimodal model, over a colour+shape-marked sheet | a disc on a groove has no name to read; a pick counts when its action does the right thing near the aim, not when a box overlaps |
| the groove's **fill** | OpenCV | the fallback tier below the model, and the witness that a value actually moved |
| the **move** | `dotool`, three ways | keyboard / groove-click / drag, none assumed to work |
| the **meaning** | config + panel geometry + the value's own digits | see below |

A moved handle is not the end of the test.  On 2026-12-23 the keyboard method moved the size handle toward
`Small` and wrote `size=S`, while the person watching saw the desktop get **bigger** - so the verdict a
slider needs is "did the thing the label promises happen, in the direction the label promises", and that has
three witnesses, none of which is the slider itself:

* **the key the control owns**: every `com.system76.CosmicPanel*/v1` key before, after each move, and after
  the restore.  The size row writes `size=` and a value whose order is knowable (`S` < `M` < `L`);
* **the panel's own geometry**: the strip's pixel height and the height of the text drawn in it
  (`panel_band` reports both).  A size control that works changes these, in the direction named on the row;
* **the digits on the row**: the opacity row prints its value, so the number is the cleanest witness of all.

A disagreement between "where the handle went" and "what got bigger/smaller" is reported as a **direction
mismatch** and the strip is photographed on both sides of the move, because the claim being made is about
what the screen looks like.  That is the validation screenshot, and it is archived whether the numbers agree
or not.

Nothing is left changed: whatever the working method moved is moved back with that same method - without
re-clicking, because a click on the groove re-sets the value (the first restore drifted by exactly one step
for that reason) - and the restore is verified by re-reading the handle, the key and the strip.  A failed
restore is printed as a warning, not asserted.

    .venv/bin/python probes/slider_control.py                  # Desktop > Panel, both slider rows
    .venv/bin/python probes/slider_control.py --page dock      # Desktop > Dock instead
    .venv/bin/python probes/slider_control.py --rows Size,100  # which rows, by the word on them
    .venv/bin/python probes/slider_control.py --dx 90          # how far along the groove to try
    .venv/bin/python probes/slider_control.py --methods keyboard,drag
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.state import run_witness  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "cosmic.slider_control"
#: rows by the word OCR reads on them, measured on 24.04: `Size smal Large` and `100`
ROWS = ("Size", "100")
#: how far along the groove to try to move, in frame pixels
DX = 120
METHODS = ("keyboard", "groove-click", "drag")
#: the panel size row's values, in the order its labels promise
SIZE_ORDER = {"S": 0, "M": 1, "L": 2}
CONFIG_SNAPSHOT = ("for d in ~/.config/cosmic/com.system76.CosmicPanel*/v1; do for f in $d/*; do "
                   "printf '%s=%s\\n' \"$(basename $(dirname $(dirname $f)))/$(basename $f)\" "
                   "\"$(tr -d '\\n' < $f 2>/dev/null | head -c 60)\"; done; done")


def config_snapshot() -> dict[str, str]:
    """Every panel config key and its value, as a dict, so a slider's effect on disk is visible."""
    answer = run_witness(CONFIG_SNAPSHOT)["stdout"]
    snapshot = {}
    for line in answer.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            snapshot[key.strip()] = value.strip()
    return snapshot


def config_diff(before: dict[str, str], after: dict[str, str]) -> dict[str, list[str]]:
    return {"appeared": [f"{key}={after[key]}" for key in sorted(after) if key not in before],
            "changed": [f"{key}={before[key]}->{after[key]}" for key in sorted(after)
                        if key in before and before[key] != after[key]],
            "vanished": [key for key in sorted(before) if key not in after]}


def strip_reading(workflow, tag: str) -> dict[str, object]:
    """The panel strip as a number: its height, and the height of the text drawn in it.

    Archived with `evidence=True` - a verdict about a size control is a claim about what the strip looks
    like, so the crop has to travel with the number.
    """
    # No fixed band height: `panel_band` tries its measured candidate heights and keeps the strip that reads
    # best, so the height it settles on *is* the measurement.  Forcing one height would compare two different
    # crops instead of two sizes of the same strip.
    band = workflow.panel_band(item_id=f"{ITEM}.strip-{tag}", evidence=True)
    reading = {"text": (band.get("text") or "")[:70], "strip_height_px": band.get("strip_height_px"),
               "band_height_px": band.get("height"), "text_height_px": band.get("text_height_px"),
               "output": band.get("output")}
    print(f"  STRIP[{tag}]: strip {reading['strip_height_px']} px tall, text "
          f"{reading['text_height_px']} px, reads {reading['text']!r}", flush=True)
    return reading


def direction_check(row: str, dx: int, before_strip: dict, after_strip: dict,
                    config_change: dict) -> tuple[str, str]:
    """Do the label's direction and the observed effect agree?  Returns (verdict, explanation)."""
    smaller_requested = dx < 0
    evidence: list[str] = []
    signals: list[int] = []

    for entry in config_change.get("appeared", []) + config_change.get("changed", []):
        _, _, value = entry.partition("=")
        token = value.split("->")[-1].strip().upper()
        if token in SIZE_ORDER:
            before_token = (value.split("->")[0].strip().upper() if "->" in value else None)
            delta = SIZE_ORDER[token] - SIZE_ORDER.get(before_token, 1)
            if delta:
                signals.append(1 if delta > 0 else -1)
                evidence.append(f"config {entry} (S<M<L order moved {'up' if delta > 0 else 'down'})")

    for key, label in (("strip_height_px", "strip height"), ("text_height_px", "text height")):
        first, second = before_strip.get(key), after_strip.get(key)
        if isinstance(first, int) and isinstance(second, int) and second != first:
            signals.append(1 if second > first else -1)
            evidence.append(f"{label} {first} -> {second} px")

    if not signals:
        return "unwitnessed", ("the value moved but neither the panel's geometry nor a sized config key "
                               "changed, so the direction cannot be checked from outside the slider")
    observed = sum(signals)
    observed_direction = 1 if observed > 0 else -1
    expected = -1 if smaller_requested else 1
    detail = "; ".join(evidence)
    if observed_direction == expected:
        return "consistent", f"moved toward {'Small' if smaller_requested else 'Large'}: {detail}"
    return "MISMATCH", (f"the handle went toward {'Small' if smaller_requested else 'Large'} but the panel "
                        f"grew {'larger' if observed_direction > 0 else 'smaller'}: {detail}")


def attempt_lines(attempts) -> list[str]:
    return [f"     - {a.get('method')} at aim {a.get('aim')}: handle dx {a.get('dx')} px, "
            f"fill {a.get('fill_px_delta')} px, frame {a.get('frame_changed_px')} px "
            f"-> moved={a.get('moved')}" for a in attempts]


def main() -> int:
    args = sys.argv[1:]
    rows = list(ROWS)
    if "--rows" in args:
        rows = args[args.index("--rows") + 1].split(",")
    page = "Panel"
    if "--page" in args:
        page = args[args.index("--page") + 1].capitalize()
    dx = int(args[args.index("--dx") + 1]) if "--dx" in args else DX
    methods = METHODS
    if "--methods" in args:
        methods = tuple(args[args.index("--methods") + 1].split(","))

    artifacts = RunArtifacts.create("/tmp/opencode/slider-runs", metadata={"probe": "slider_control"})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    if not workflow.open_settings(item_id=ITEM).success:
        print("SETUP: settings window did not open", flush=True)
        return 1
    nav = workflow.go_to_page("desktop", item_id=ITEM)
    print(f"SETUP desktop page: {nav.success} {nav.summary}", flush=True)
    sub = workflow.open_subpage(page, item_id=ITEM)
    print(f"SETUP {page} sub-page: {sub.success} {sub.summary}", flush=True)
    if not sub.success:
        return 1
    words = workflow.content_words(item_id=ITEM)
    print(f"PAGE {page} reads: {(words.get('text') or '')[:240]!r}", flush=True)

    config_at_start = config_snapshot()
    print(f"CONFIG at start: {config_at_start}", flush=True)
    strip_at_start = strip_reading(workflow, "start")

    results, moved_anything = [], False
    for label in rows:
        print(f"\n---- row {label!r} ----", flush=True)
        row = workflow._slider_band(label, item_id=ITEM)
        if not row.get("found"):
            print(f"  GAP: no row read for {label!r}: {row.get('note')}; words: {row.get('words')}", flush=True)
            results.append({"row": label, "verdict": "row not readable"})
            continue
        print(f"  ROW {label!r} reads: {row['row_words']!r}; band {row['band']}", flush=True)
        before_track = workflow.slider_read(label, item_id=ITEM, band=row["band"])
        strip_before = strip_reading(workflow, f"before-{label}")
        config_before = config_snapshot()

        report = workflow.slide(label, dx=dx, item_id=ITEM, methods=methods)
        moved_anything = moved_anything or report.get("worked") is not None
        entry = {"row": label, "handle_before": before_track.get("handle"),
                 "ratio_before": before_track.get("ratio"), "groove": before_track.get("groove"),
                 "aim": report.get("aim"), "aim_source": report.get("location", {}).get("source"),
                 "worked": report.get("worked"),
                 "attempts": [{k: a.get(k) for k in
                               ("method", "aim", "dx", "dy", "focus_click_dx", "fill_px_delta",
                                "frame_changed_px", "moved")}
                              for a in report.get("attempts", [])]}
        print(f"  AIM: {report.get('aim')} from {entry['aim_source']}; model rounds: "
              f"{len(report.get('location', {}).get('rounds') or [])}", flush=True)
        for line in attempt_lines(entry["attempts"]):
            print(line, flush=True)

        if report.get("worked"):
            print(f"  WORKED: {report['worked']}", flush=True)
            strip_after = strip_reading(workflow, f"after-{label}")
            config_change = config_diff(config_before, config_snapshot())
            print(f"  CONFIG diff from this move: {config_change}", flush=True)
            verdict, explanation = direction_check(label, dx, strip_before, strip_after, config_change)
            entry["semantics"] = {"verdict": verdict, "detail": explanation,
                                  "strip_before": strip_before, "strip_after": strip_after,
                                  "config": config_change}
            print(f"  SEMANTICS {label!r}: {verdict} - {explanation}", flush=True)
            if verdict == "MISMATCH":
                print("  the two strip crops named in this line are the finding: "
                      f"`{ITEM}.strip-before-{label}` and `{ITEM}.strip-after-{label}`", flush=True)

            back = workflow.slide(label, dx=-dx, item_id=ITEM, methods=(report["worked"],),
                                  aim=report.get("aim"),
                                  click_to_focus=report["worked"] != "keyboard")
            entry["restore"] = {"worked": back.get("worked"), "aim": back.get("aim"),
                                "attempts": [{k: a.get(k) for k in ("method", "dx", "moved")}
                                             for a in back.get("attempts", [])]}
            for line in attempt_lines(entry["restore"]["attempts"]):
                print(line, flush=True)
            after_track = workflow.slider_read(label, item_id=ITEM, band=row["band"],
                                               accent=before_track.get("accent") or None)
            after_handle = after_track.get("handle") or {}
            before_handle = before_track.get("handle") or {}
            drift = abs(int(after_handle.get("x", -999)) - int(before_handle.get("x", -999)))
            strip_restored = strip_reading(workflow, f"restored-{label}")
            config_restored = config_diff(config_at_start, config_snapshot())
            entry["restore_drift_px"] = drift
            entry["config_left_changed"] = config_restored
            if drift > 8 or config_restored["appeared"] or config_restored["changed"]:
                print(f"  WARNING: not fully restored - handle drift {drift} px, config still differs: "
                      f"{config_restored}.  The bundle's strip crops decide what state the box is in.",
                      flush=True)
            else:
                print(f"  RESTORED: handle back at {after_handle}, panel config identical to the start",
                      flush=True)
        else:
            print(f"  NO METHOD MOVED THIS VALUE at any aim the loop tried ({report.get('note')}). "
                  f"The model's picks and what each one did are in this bundle's `slider-handle` "
                  f"detections - that is a locator gap, not a verdict about the control.", flush=True)
        results.append(entry)

    print(f"\nCONFIG after everything: {config_snapshot()}", flush=True)

    print("\n==== HOW THE SLIDERS WERE HANDLED, AND WHAT THEY DID ====", flush=True)
    for entry in results:
        print(f"  {entry['row']!r}: moved={bool(entry.get('worked'))} via {entry.get('worked')} "
              f"aim={entry.get('aim')} ({entry.get('aim_source')})", flush=True)
        for line in attempt_lines(entry.get("attempts", [])):
            print(line, flush=True)
        if entry.get("semantics"):
            print(f"     - meaning: {entry['semantics']['verdict']} - {entry['semantics']['detail']}",
                  flush=True)
        if "restore_drift_px" in entry:
            print(f"     - restore drift {entry['restore_drift_px']} px, "
                  f"config left changed: {entry.get('config_left_changed')}", flush=True)
    strip_reading(workflow, "end")
    closed = workflow.close_settings(item_id=ITEM)
    print(f"CLOSED settings: {closed.success} {closed.summary}", flush=True)
    mismatch = any((entry.get("semantics") or {}).get("verdict") == "MISMATCH" for entry in results)
    if mismatch:
        print("DIRECTION MISMATCH on at least one slider - a product finding, see the strip crop pairs",
              flush=True)
    return 0 if moved_anything else 2


if __name__ == "__main__":
    raise SystemExit(main())
