#!/usr/bin/env python3
"""Does a slider's handle start where its value is?

Reported by the person watching on 2026-12-23, after a probe moved the Panel **size** slider and the desktop
got *bigger* even though the handle had moved toward `Small`:

> the page loads with that slider in the wrong position - the actual config thinks the slider should be all
> the way to small but it actually started in the middle, you moved it to a point between small and the
> middle and it resized up from small to where the slider ended up

That is a testable claim, and it is testable precisely because the harness keeps the two things apart:

* **the handle's position**, measured on the row (the accent fill's end / the disc's column, on the groove
  OCR bounds) and aimed at by the multimodal model;
* **the value in force**, which is not on the row at all: for the size row it is `size=` in
  `~/.config/cosmic/com.system76.CosmicPanel.Panel/v1/`, and the physical consequence is the top panel's own
  geometry - the strip's pixel height and the height of the text drawn in it.

So this probe reads all three **before touching anything**, then steps the value one arrow press at a time
(no clicks - a click on a groove sets the value, measured), reading all three after every press.  The result
is a table of `handle x` against `config value` against `strip height`.  The claim is decided by whether
those columns move together, and in the same order the row's own labels promise (`Small` < `Large`).

Verdicts it can reach:

| verdict | meaning |
| --- | --- |
| `handle not at value` | the row's initial handle position does not match the value/geometry in force - the reported bug |
| `order ok` | each step moved the value and the panel in the labelled direction |
| `order broken` | a step changed one witness and not the other, or moved them opposite ways |
| `no effect` | arrow keys do nothing here, so the row cannot be stepped without clicking - reported, not asserted |

Every step archives the slider row and the panel strip, because the claim is about what is drawn.  The value
is put back at the end by stepping the arrows the other way, and the restore is verified against the config
key - a leftover value is printed as a warning.

    .venv/bin/python probes/slider_calibration.py                # Desktop > Panel, the size row
    .venv/bin/python probes/slider_calibration.py --presses 4    # how many single steps to take
    .venv/bin/python probes/slider_calibration.py --row 100      # the opacity row instead
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.state import run_witness  # noqa: E402
from harness.dotool import key  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "cosmic.slider_calibration"
SIZE_KEY_GLOB = "~/.config/cosmic/com.system76.CosmicPanel*/v1/size"
PANEL_KEYS_GLOB = "~/.config/cosmic/com.system76.CosmicPanel*/v1/*"
SIZE_ORDER = {"(unset)": 1, "S": 0, "M": 1, "L": 2}


def size_value() -> str:
    answer = run_witness(f"for f in {SIZE_KEY_GLOB}; do tr -d '\\n' < $f; done")["answer"]
    return answer.strip() or "(unset)"


def panel_keys() -> dict[str, str]:
    answer = run_witness(f"for f in {PANEL_KEYS_GLOB}; do printf '%s=%s\\n' \"$(basename $f)\" "
                         f"\"$(tr -d '\\n' < $f 2>/dev/null | head -c 40)\"; done")["stdout"]
    return {line.split("=", 1)[0].strip(): line.split("=", 1)[1].strip()
            for line in answer.splitlines() if "=" in line}


def main() -> int:
    args = sys.argv[1:]
    row = args[args.index("--row") + 1] if "--row" in args else "Size"
    presses = int(args[args.index("--presses") + 1]) if "--presses" in args else 3
    # With --positions, the clicks are the experiment: no keyboard focus is needed, and hunting for a
    # click that leaves the value alone is pointless on a control that snaps to a step for every click.
    positions = [float(value) for value in args[args.index("--positions") + 1].split(",")] \
        if "--positions" in args else None
    presses = 0 if positions else presses

    artifacts = RunArtifacts.create("/tmp/opencode/slider-calibration-runs",
                                    metadata={"probe": "slider_calibration", "row": row})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    if not workflow.open_settings(item_id=ITEM).success:
        print("SETUP: settings window did not open", flush=True)
        return 1
    nav = workflow.go_to_page("desktop", item_id=ITEM)
    print(f"SETUP desktop page: {nav.success} {nav.summary}", flush=True)
    sub = workflow.open_subpage("Panel", item_id=ITEM)
    print(f"SETUP Panel sub-page: {sub.success} {sub.summary}", flush=True)
    if not sub.success:
        return 1

    def state(tag: str) -> dict[str, object]:
        """All three witnesses at one moment: the handle on screen, the value on disk, the panel as drawn."""
        band = workflow._slider_band(row, item_id=ITEM)
        track = workflow.slider_read(row, item_id=ITEM, band=band.get("band"), evidence_crop=True)
        strip = workflow.panel_band(item_id=f"{ITEM}.strip-{tag}", evidence=True)
        reading = {"tag": tag, "handle": track.get("handle"), "fill": track.get("fill"),
                   "text_y": [strip.get("text_y_min"), strip.get("text_y_max")],
                   "groove": track.get("groove"), "ratio": track.get("ratio"),
                   "size_value": size_value(), "panel_keys": panel_keys(),
                   "strip_height_px": strip.get("strip_height_px"),
                   "text_height_px": strip.get("text_height_px"),
                   "strip_text": (strip.get("text") or "")[:60]}
        print(f"  STATE[{tag}]: handle {reading['handle']} ratio {reading['ratio']} | "
              f"size={reading['size_value']} | strip band {reading['strip_height_px']} px, "
              f"text {reading['text_height_px']} px tall at y {reading['text_y']}", flush=True)
        return reading

    print("\n==== BEFORE ANY INPUT: is the handle where the value is? ====", flush=True)
    start = state("start")

    # The handle has to be focused without changing the value.  A click on the groove sets the value (that is
    # what the earlier probe measured), so the aim has to be the disc itself: the model's pick, and the pick
    # is accepted only if clicking it leaves the handle where it was.
    focus = workflow.focus_slider(row, item_id=ITEM) if not positions else {}
    focus = focus if not positions else {"aim": None, "focused": False, "attempts": [],
                                         "location": {"source": "skipped: position sweep"}}
    focused = focus.get("aim") if focus.get("focused") else None
    print(f"  FOCUS: aim {focus.get('aim')} via {focus.get('location', {}).get('source')}, "
          f"accepted={focus.get('focused')}", flush=True)
    if focus.get("attempts"):
        for attempt in focus["attempts"]:
            print(f"     - click at {attempt.get('aim')}: handle moved {attempt.get('dx')} px -> "
                  f"{'the disc' if attempt.get('stayed_put') else 'beside the disc'}", flush=True)
    if focused is None:
        print("  GAP: no aim was found whose click leaves the value alone, so this row cannot be stepped "
              "without also setting it - which is itself worth knowing, but it means the step table below "
              "cannot be attributed to the arrow keys", flush=True)

    positions_taken = []
    if positions:
        # The mapping the finding needs: value -> what the panel is drawn like.  Clicking is the input this
        # control actually takes (every click on its groove snaps the value, measured), and the three points
        # are the groove's own ends and middle, taken from the pixel read rather than guessed.
        band = workflow._slider_band(row, item_id=ITEM)
        groove = (workflow.slider_read(row, item_id=ITEM, band=band.get("band")) or {}).get("groove")
        if not groove:
            print("GAP: the groove could not be read, so no position can be named", flush=True)
        else:
            start_value = start["size_value"]
            reproduced = None
            for fraction in positions:
                x = int(groove[0] + groove[2] * fraction)
                y = (start.get("handle") or {}).get("y", groove[1] + groove[3] // 2)
                workflow._click_frame(x, y, note=f"clicking the {row!r} groove at {fraction:.0%} of it",
                                      item_id=ITEM)
                import time as _time

                _time.sleep(1.4)
                reading = state(f"pos-{int(fraction * 100)}")
                reading["click_fraction"] = fraction
                reading["click_x"] = x
                positions_taken.append(reading)
                if reading["size_value"] == start_value:
                    reproduced = (x, y)
            for reading in positions_taken:
                print(f"  click at {reading['click_fraction']:.0%} of the groove (x={reading['click_x']}) "
                      f"-> size={reading['size_value']}, band {reading['strip_height_px']} px, text "
                      f"{reading['text_height_px']} px at y {reading['text_y']}", flush=True)
            values_seen = [r["size_value"] for r in positions_taken]
            bands = [r["strip_height_px"] for r in positions_taken]
            texts = [r["text_height_px"] for r in positions_taken]
            print(f"  SWEEP  size   : {values_seen}", flush=True)
            print(f"  SWEEP  band   : {bands}", flush=True)
            print(f"  SWEEP  text   : {texts}", flush=True)
            pairs = {(value, band_px, text_px) for value, band_px, text_px in zip(values_seen, bands, texts)}
            if len({value for value, _, _ in pairs}) < len(pairs):
                print("  SWEEP VERDICT: at least two different stored values draw the same panel geometry, "
                      "or the same value draws two geometries - the strip crops in this bundle decide",
                      flush=True)
            if reproduced:
                workflow._click_frame(reproduced[0], reproduced[1],
                                      note="restoring the starting value", item_id=ITEM)
                import time as _time

                _time.sleep(1.2)
                print(f"  RESTORE: clicked back to x={reproduced[0]}, size is now {size_value()!r} "
                      f"(started as {start_value!r})", flush=True)

    print("\n==== ONE ARROW PRESS AT A TIME (no clicks) ====", flush=True)
    steps = []
    if focused is not None:
        for index in range(presses):
            key("right")
            import time as _time

            _time.sleep(1.2)
            reading = state(f"right{index + 1}")
            reading["press"] = f"right #{index + 1}"
            steps.append(reading)
        for index in range(presses):
            key("left")
            import time as _time

            _time.sleep(1.2)
            reading = state(f"left{index + 1}")
            reading["press"] = f"left #{index + 1}"
            steps.append(reading)

    print("\n==== WHAT THE COLUMNS SAY ====", flush=True)
    sequence = [start] + positions_taken + steps
    handles = [s["handle"]["x"] if s.get("handle") else None for s in sequence]
    values = [s["size_value"] for s in sequence]
    strips = [s["strip_height_px"] for s in sequence]
    texts = [s["text_height_px"] for s in sequence]
    print(f"  handle x      : {handles}", flush=True)
    print(f"  size value    : {values}", flush=True)
    print(f"  strip height  : {strips}", flush=True)
    print(f"  text height   : {texts}", flush=True)

    verdicts: list[str] = []
    if any(value != values[0] for value in values[1:]) or any(h is not None and handles[0] is not None
                                                              and h != handles[0] for h in handles[1:]):
        # Do the handle and the value move together, and does the panel follow in the same direction?
        disagreements = []
        for index in range(1, len(sequence)):
            previous, current = sequence[index - 1], sequence[index]
            handle_dx = ((current["handle"]["x"] - previous["handle"]["x"])
                         if current.get("handle") and previous.get("handle") else 0)
            order_delta = (SIZE_ORDER.get(current["size_value"], 1)
                           - SIZE_ORDER.get(previous["size_value"], 1))
            strip_delta = ((current["strip_height_px"] or 0) - (previous["strip_height_px"] or 0)
                           if current.get("strip_height_px") and previous.get("strip_height_px") else 0)
            press_right = str(current.get("press", "")).startswith("right")
            if order_delta and handle_dx and (order_delta > 0) != (handle_dx > 0):
                disagreements.append(f"{current.get('press')}: value "
                                     f"{previous['size_value']}->{current['size_value']} but handle moved "
                                     f"{handle_dx:+d} px")
            if order_delta and strip_delta and (order_delta > 0) != (strip_delta > 0):
                disagreements.append(f"{current.get('press')}: value "
                                     f"{previous['size_value']}->{current['size_value']} but strip height "
                                     f"{previous['strip_height_px']}->{current['strip_height_px']} px")
            if press_right and order_delta == 0 and handle_dx == 0 and strip_delta == 0:
                disagreements.append(f"{current.get('press')}: nothing at all changed")
        verdicts.append("order broken: " + "; ".join(disagreements) if disagreements else "order ok")
    else:
        verdicts.append("no effect: the arrow keys changed neither the handle nor the value")

    # The reported bug itself: the row's initial handle position against the size actually in force.
    ratio, initial_value = start.get("ratio"), start["size_value"]
    if ratio is not None:
        expected = {"S": 0.0, "M": 0.5, "L": 1.0}.get(initial_value.upper(), None)
        if expected is not None and abs(ratio - expected) > 0.2:
            verdicts.append(
                f"handle not at value: the row drew its handle at ratio {ratio} of the groove while the "
                f"size in force was {initial_value!r} (which draws the strip {start['strip_height_px']} px "
                f"tall with {start['text_height_px']} px text) - the row's initial position does not match "
                f"the value, so clicking anywhere on the groove resizes the panel to the click, not by a step")
        else:
            verdicts.append(f"initial position matches the value ({ratio} for {initial_value!r})")

    for verdict in verdicts:
        print(f"  VERDICT: {verdict}", flush=True)

    if size_value() != values[0]:
        wanted = values[0]
        for direction in ("left", "right"):
            for _ in range(6):
                current = size_value()
                if current == wanted:
                    break
                key(direction)
                import time as _time

                _time.sleep(1.0)
            if size_value() == wanted:
                break
        print(f"  restore attempt: size is now {size_value()!r}, wanted {wanted!r}", flush=True)
    if size_value() != values[0]:
        print(f"  WARNING: the size value is {size_value()!r}, it was {values[0]!r} at the start - "
              f"restore by clicking the row and stepping the arrows, or restart the panel", flush=True)
    else:
        print(f"  RESTORED: size value back to {size_value()!r}", flush=True)
    closed = workflow.close_settings(item_id=ITEM)
    print(f"CLOSED settings: {closed.success} {closed.summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
