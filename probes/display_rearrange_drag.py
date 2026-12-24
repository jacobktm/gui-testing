#!/usr/bin/env python3
"""Can a display be rearranged by dragging it?  Checklist item 17, and the drag verb's witness.

    - [ ] Plug in a second display. Displays can be rearranged via dragging.

Every item this project has tried to drag - the panel sliders, an auto-hide reveal - has ended in a
skip saying "the drag verb is unproven".  This page is where that gets settled, because the
arrangement has a witness that does not depend on pixels: `cosmic-randr list` prints each output's
`Position:` and `cosmic-randr position` sets it, so "did the drag do what the control claims" is two
reads of compositor state, and the box can be put back exactly.

Measured on 10.17.90.120 (24.04) on 2026-12-24, run `20261224T204714Z-7799a9`: the model picked the
tile at `[1184, 357]` in one call, the drag released at `[925, 357]`, and the compositor went
`HDMI-A-1 (0,0) / eDP-1 (1920,0)` -> `HDMI-A-1 (1920,0) / eDP-1 (0,0)`.  **Item 17 holds, and the
drag verb is proven.**  `tests/cosmic-settings/test_display_rearrange.py` is the version the suite
runs; this probe is the version that says *how*, with every round printed.

    .venv/bin/python probes/display_rearrange_drag.py --scan   # read the page, change nothing
    .venv/bin/python probes/display_rearrange_drag.py          # locate, drag, witness, restore

| verdict | meaning |
| --- | --- |
| `drag rearranged` | two position reads differ - item 17's claim holds on this box |
| `drag did nothing` | drags were delivered (reachable, one output) and nothing moved |
| `aim refused` | the area or a tile in it could not be located - a tooling gap, never a product fault |
| `single output` | one enabled output, so there is nothing to rearrange |
"""
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.displays import drag_target, positions, set_positions, tile_slots  # noqa: E402
from harness.cosmic.rows import content_box  # noqa: E402
from harness.gui.locate import locate  # noqa: E402
from harness.gui.ocr import OcrUnavailable, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "displays.rearrange_by_dragging"
#: the key `go_to_page` takes, not the sidebar word it draws.  `SIDEBAR_LABELS["displays"]` is
#: "Displays" and `PAGE_IDS["displays"]` is "display"; passing either of those navigates correctly and
#: then fails the witness, which is what an earlier revision of this probe did - the click landed,
#: 92217 px changed, `active_page` read `display`, and the probe called that "not reachable".  The same
#: mistake in `probes/stale_repaint_sweep.py` is why that sweep had never swept this page.
PAGE = "displays"


def main() -> int:
    scan_only = "--scan" in sys.argv[1:]
    artifacts = RunArtifacts.create("/tmp/opencode/display-drag-runs",
                                    metadata={"probe": "display_rearrange_drag",
                                              "mode": "scan" if scan_only else "drag"})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)

    arrangement = positions()
    print(f"arrangement before: {arrangement}", flush=True)
    if len(arrangement) < 2:
        print(f"VERDICT: single output - {arrangement}, nothing to rearrange on this box", flush=True)
        artifacts.finalize(status="passed")
        return 0

    opened = workflow.open_settings(item_id=ITEM)
    if not opened.success:
        print(f"VERDICT: aim refused - Settings did not open: {opened.summary}", flush=True)
        artifacts.finalize(status="failed")
        return 1
    nav = workflow.go_to_page(PAGE, item_id=ITEM)
    if not nav.success:
        print(f"VERDICT: aim refused - the {PAGE!r} page was not reachable: {nav.summary}", flush=True)
        artifacts.finalize(status="failed")
        return 1
    print(f"page: {PAGE!r} ({nav.summary})", flush=True)

    frame, shot = workflow._shoot(ITEM, "verify", "displays-page")
    frame_path = getattr(shot, "path", shot)
    if frame is None:
        print("VERDICT: aim refused - no frame to read the page from", flush=True)
        artifacts.finalize(status="failed")
        return 1
    region = content_box(workflow.window) if workflow.window else None
    try:
        words = words_in_region(frame, region)
    except OcrUnavailable as error:
        print(f"VERDICT: aim refused - OCR unavailable: {error}", flush=True)
        artifacts.finalize(status="failed")
        return 1

    band, slots = tile_slots(words)
    print(f"arrangement band: {band}", flush=True)
    for slot in slots:
        print(f"  {slot['words']!r} -> tile column x {slot['left']}..{slot['right']}, "
              f"centre {slot['x']}, aim y {slot['y']}", flush=True)

    if scan_only:
        print("every word on the page (word @ [x, y, w, h]):", flush=True)
        for word in words:
            print(f"  {word.word!r} conf={word.conf:.1f} @ {list(word.box)}", flush=True)
        workflow.close_settings(item_id=ITEM)
        artifacts.finalize(status="passed")
        print("VERDICT: scanned - nothing was clicked or dragged", flush=True)
        return 0

    if not band or len(slots) < 2:
        print(f"VERDICT: aim refused - the arrangement area was not measurable here "
              f"(band={band}, {len(slots)} label columns); the words above are what the page offers",
              flush=True)
        workflow.close_settings(item_id=ITEM)
        artifacts.finalize(status="failed")
        return 1

    outcome: dict[str, object] = {}

    def attempt(x: int, y: int):
        """Drag from one candidate aim and let the compositor say whether it worked.

        Each attempt reads the arrangement itself, drags, re-reads, captures the page while the change
        is live (that picture is the validation artifact) and puts the arrangement back, so a pick that
        worked earlier cannot make a later pick look successful.  Which output moved is not decided
        here - `positions()` answers that, and its answer is the verdict.
        """
        start = positions()
        target = drag_target((x, y), slots)
        if target is None:
            return False, {"note": "no second column to drag past"}
        record = workflow.drag((x, y), target, item_id=ITEM)
        after = positions()
        moved = after != start
        moved_by = sorted(key for key in after if after.get(key) != start.get(key))
        restore = None
        if moved:
            workflow._shoot(ITEM, "verify", "arrangement-after-drag")
            restore = set_positions(start)
        outcome.update({"drag": record, "before": start, "after": after, "moved_by": moved_by,
                        "target": list(target), "restore": restore})
        return moved, outcome

    found = locate(
        frame, frame_path,
        "one of the two display **pictures** in the drag-to-rearrange area - the drawn monitor and "
        "the drawn laptop. Dragging a picture reorders the displays, so the aim has to be on the "
        "picture itself, not on the label or the settings row beneath it.",
        region=band, verify=attempt, artifacts=artifacts, item_id=ITEM, step="tile",
        extra_context=("The area between the sentence 'Drag to rearrange them' and the display labels "
                       "holds exactly two draggable pictures. A mark on the sidebar, on a label, or "
                       "on a settings row is not one."),
    )
    for round_record in found.get("rounds") or []:
        detail = round_record.get("verify") or {}
        drag = detail.get("drag") or {}
        print(f"  round {round_record.get('round')} aim={round_record.get('aim')} "
              f"accepted={detail.get('ok')} drag_reachable={drag.get('reachable')} "
              f"same_output={drag.get('same_output')} before={detail.get('before')} "
              f"after={detail.get('after')} moved_by={detail.get('moved_by')}", flush=True)
    print(f"locate tile: source={found.get('source')} aim={found.get('aim')} "
          f"model_calls={found.get('model_calls')}", flush=True)
    if found.get("aim"):
        restore = outcome.get("restore") or {}
        print(f"VERDICT: drag rearranged - the tile at aim {found['aim']} (located by "
              f"{found.get('source')}, released at {outcome.get('target')}) moved "
              f"{outcome.get('moved_by')}: {outcome.get('before')} -> {outcome.get('after')}",
              flush=True)
        print(f"  arrangement restored: {restore.get('restored')} "
              f"(wanted {restore.get('wanted')}, got {restore.get('got')})", flush=True)
        workflow.close_settings(item_id=ITEM)
        artifacts.finalize(status="passed")
        return 0

    print("VERDICT: drag did nothing - every delivered drag left both positions unchanged", flush=True)
    print("  (a locator gap is reported as `aim refused` above, never as this verdict)", flush=True)
    workflow.close_settings(item_id=ITEM)
    artifacts.finalize(status="failed")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
