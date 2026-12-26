#!/usr/bin/env python3
"""Why COSMIC Settings opens where it opens, and what - if anything - moves it.

The finding this probe exists to settle: on 24.04 the settings window's placement decides whether this harness
can read the page at all.  Two whole-suite runs of the same 33 items, same box, same arrangement:

    20261225T215822Z… / 20261225T215842Z-a86baa   window [431, 161, 1059, 798]   on eDP-1   (scale 2)  31 pass / 2 skip
    20261226T015444Z-ad7887                       window [2353, 131, 1057, 797]  on HDMI-A-1 (scale 1) 25 pass / 6 skip

The six skips were reading and aiming gaps - `System & accounts` unreadable in the sidebar, the Device-name caret
never established, display-tile aims refused before input - and all of them are what scale-1 text and a
non-normalised output produce.

The obvious lever, "close it and open it again", is **measured dead** (bundle `20261226T053021Z-9d8523`): three
launches, the same box to the pixel -

    launch 1  [2353, 131, 1057, 797]  on HDMI-A-1   197240 px changed
    launch 2  [2353, 131, 1057, 797]  on HDMI-A-1   197262 px changed
    launch 3  [2353, 131, 1057, 797]  on HDMI-A-1   197401 px changed

So the placement is a memory, not a roll.  This probe looks for what holds that memory and whether anything else
moves it.  Every phase answers the same way: **the measured window box**, never a guess from geometry, and never
a frame diff taken as a verdict.

    .venv/bin/python probes/window_placement.py            # phases A, B, D (nothing written)
    .venv/bin/python probes/window_placement.py --write    # also phase C: try the keys phase B found

| phase | question | how it answers |
| --- | --- | --- |
| A | is the placement deterministic? | launch, measure, close, repeat: identical boxes means memory |
| B | what does a launch/close cycle write? | snapshot and diff of `~/.config/cosmic` and `~/.local/state/cosmic` |
| C | does any key phase B found *cause* the placement? | rewrite one key's numbers, re-launch, measure, restore |
| D | does the pointer's output decide it? | park the pointer on each enabled output, launch, measure |

Nothing here is a product verdict: a settings window that opens on the small-text output is a fact about session
state, and the harness has to work with the layout it is given.
"""
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.state import (  # noqa: E402
    CONFIG_ROOT,
    STATE_ROOT,
    diff_config,
    read_config_value,
    settings_running,
    snapshot_config,
)
from harness.display.randr import cosmic_randr, enabled_outputs, output_at, to_norm  # noqa: E402
from harness.dotool import key, mouseto, type_text  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "added.window_placement"
#: how long the window is given to appear before it is measured, and how long to stay closed between launches
OPEN_WAIT = 4.0
CLOSE_WAIT = 2.0
#: only this app's own state is ever rewritten, and only when `--write` was asked for
WRITABLE_PREFIX = "com.system76.CosmicSettings"


def measure(workflow: CosmicSettingsWorkflow, label: str, artifacts: RunArtifacts) -> dict:
    """Launch COSMIC Settings, record the window box it produced, and close it again."""
    workflow.close_window()
    workflow._closed = False
    if settings_running():
        print(f"  [{label}] a settings window was already open: closing it", flush=True)
        workflow.close_window()
        time.sleep(CLOSE_WAIT)
    baseline, _ = workflow._shoot(ITEM, "setup", f"{label}-baseline")
    workflow.baseline = baseline

    key("leftmeta")
    time.sleep(1.2)
    type_text("cosmic settings", delay=0.09)
    time.sleep(1.0)
    key("enter")
    time.sleep(OPEN_WAIT)
    frame, _ = workflow._shoot(ITEM, "verify", f"{label}-opened", evidence=True)
    from harness.gui.framediff import changed

    _total, boxes = changed(workflow.baseline, frame) if frame is not None else (0, [])
    box = boxes[0] if boxes else None
    landed = None
    if box:
        here = output_at(workflow.outputs, box[0] + box[2] // 2, box[1] + box[3] // 2)
        landed = here.name if here else None
    record = {"label": label, "window": box, "on": landed, "boxes": [list(b) for b in boxes[:3]]}
    artifacts.save_detection(ITEM, "verify", record, step=f"placement-{label}")
    print(f"  [{label}] window {box} on {landed} (alive={settings_running()})", flush=True)
    workflow._closed = False
    workflow.close_window()
    time.sleep(CLOSE_WAIT)
    return record


def park_pointer(outputs, output_name: str) -> dict:
    """Put the pointer at the centre of one enabled output, converted through that output."""
    target = next((out for out in outputs if out.name == output_name), None)
    if target is None:
        return {"output": output_name, "note": "no such output"}
    width, height = target.logical
    norm_x, norm_y, chosen, reachable = to_norm(outputs, width // 2, height // 2)
    if not reachable:
        return {"output": output_name, "note": "the centre is not reachable"}
    mouseto((norm_x, norm_y))
    time.sleep(0.6)
    return {"output": chosen.name if chosen else output_name,
            "norm": [round(norm_x, 4), round(norm_y, 4)], "frame_point": [width // 2, height // 2]}


def main() -> int:
    write_mode = "--write" in sys.argv[1:]
    artifacts = RunArtifacts.create(
        "/tmp/opencode/window-placement-runs",
        metadata={"probe": "window_placement", "write": write_mode})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)

    outputs = cosmic_randr()
    live = enabled_outputs(outputs)
    print(f"layout: {[(out.name, out.position, out.scale, out.logical, out.enabled) for out in outputs]}",
          flush=True)
    if len(live) < 2:
        print("VERDICT single output: there is no output choice for a window to get wrong", flush=True)
        return 0

    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    workflow.outputs = outputs
    workflow.frame = None
    workflow._layout(ITEM)

    biggest = max(live, key=lambda out: (out.scale, out.logical[0] * out.logical[1]))
    other = min(live, key=lambda out: (out.scale, out.logical[0] * out.logical[1]))
    print(f"scale-2 / readable output: {biggest.name} (scale {biggest.scale}); "
          f"the other: {other.name} (scale {other.scale})", flush=True)

    results: dict[str, object] = {}

    # ---- A: is the placement deterministic?
    print("== phase A: launch / measure / close, twice", flush=True)
    results["A"] = [measure(workflow, "A1", artifacts), measure(workflow, "A2", artifacts)]
    same = [item["window"] for item in results["A"]]
    print(f"  boxes: {same}  identical={same[0] == same[1]}", flush=True)

    # ---- B: what does one cycle write?
    print("== phase B: the keys a launch/close cycle touches", flush=True)
    before = {root: snapshot_config(root) for root in (CONFIG_ROOT, STATE_ROOT)}
    results["B"] = measure(workflow, "B1", artifacts)
    changed_keys = {}
    for root, snap in before.items():
        delta = diff_config(snap, snapshot_config(root))
        changed_keys[str(root)] = delta
        print(f"  {root}: {delta}", flush=True)
    artifacts.save_detection(ITEM, "verify", {"changed_keys": changed_keys}, step="keys-a-cycle")

    # ---- D: does the output the pointer sits on decide it?
    print("== phase D: pointer parked on each enabled output", flush=True)
    results["D"] = {}
    for name in (biggest.name, other.name, biggest.name):
        parked = park_pointer(workflow.outputs, name)
        print(f"  pointer -> {parked}", flush=True)
        results["D"][name] = measure(workflow, f"D-{name}", artifacts)
    boxes_d = {name: item["window"] for name, item in results["D"].items()}
    print(f"  pointer hypothesis: {boxes_d}  decides placement="
          f"{len(set(str(box) for box in boxes_d.values())) > 1}", flush=True)

    # ---- C: does a key phase B found *cause* the placement?
    if write_mode:
        # Every key a cycle wrote, under either root, that this app owns - `appeared` counts as well as
        # `changed`, because COSMIC stores a key only once it differs from its default, so the placement's
        # first write shows up as a new file rather than a modified one.
        candidates = sorted({(str(root), name)
                             for root, delta in changed_keys.items()
                             for name in list(delta.get("appeared") or []) + list(delta.get("changed") or [])
                             if WRITABLE_PREFIX in name})
        print(f"== phase C: rewriting numeric values under {WRITABLE_PREFIX}: {candidates}", flush=True)
        if not candidates:
            print("  nothing writable-looking was written by a launch/close cycle: the placement is not in "
                  "this app's config, or it is written by the compositor", flush=True)
        results["C"] = []
        for root_name, key_name in candidates:
            root = Path(root_name).expanduser()
            original = read_config_value(root, key_name)
            if original is None or not any(char.isdigit() for char in original):
                print(f"  [{key_name}] no numeric content to perturb ({original!r}): skipped", flush=True)
                continue
            shifted = "".join(str((int(char) + 1) % 10) if char.isdigit() else char for char in original)
            (root / key_name).write_text(shifted)
            print(f"  [{key_name}] {original!r} -> {shifted!r}", flush=True)
            results["C"].append({"key": f"{root_name}/{key_name}", "wrote": shifted,
                                 "placement": measure(workflow, f"C-{key_name}", artifacts)})
            (root / key_name).write_text(original)
            print(f"  [{key_name}] restored {original!r}", flush=True)
    else:
        print("== phase C skipped (pass --write to try the keys phase B found)", flush=True)

    print("VERDICT placement boxes: " + str({
        label: (item.get("window") if isinstance(item, dict) else [x.get("window") for x in item])
        for label, item in results.items()}), flush=True)
    print(f"END {artifacts.run_dir}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
