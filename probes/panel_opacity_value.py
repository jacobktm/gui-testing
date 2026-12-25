#!/usr/bin/env python3
"""What does the Panel page's `Background opacity` row actually show, and can it be set to a value?

The slider test added for this page drags the row and witnessed the move (`2` -> `0`, run
`20261224T234532Z-a084c7`) - and left the box at `0`, fully transparent, because it had no restore.  A lab box
quietly changed by a test is worse than a skipped test: every later run's baseline stops meaning anything.
So before anything is put back, three questions have to be measured, and this probe answers them without
assuming any of the answers:

    1. **what is the value on screen?**  read from the row's own pixels, first by OCR and then, because
       tesseract drops the lone digit the row prints, by the model over an enlarged crop;
    2. **what is its range and where is the handle?**  the groove line and the accent fill, from
       `harness/gui/slider.py`, next to the number, so the two can be compared rather than assumed equal;
    3. **what does the store hold?**  every key under the cosmic config and state roots whose name suggests
       this control (`alpha`, `opacity`, `background`), diffed before and after, because on a fresh install a
       default may be stored nowhere at all - which is what was measured for the time applet's `show_seconds`.

With ``--set N`` it also answers the question the box needs: drag towards `N` and report where it ended up.
Each step is scored by the value it actually produced, and the probe prints the value it found at every step,
so a control that cannot be aimed is reported as what it is rather than left as a guess.

| verdict | meaning |
| --- | --- |
| `value read` | the row's number is legible to this harness - and the tier that read it is named |
| `value unreadable` | neither OCR nor the model read a number: a perception gap, and the frames say so |
| `no such row` | the Panel page has no opacity row - the words printed here show what it has |

Run: ``.venv/bin/python probes/panel_opacity_value.py`` (read-only), or
``.venv/bin/python probes/panel_opacity_value.py --set 100`` to aim it at a value.
"""
import argparse  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.state import (CONFIG_ROOT, STATE_ROOT, diff_config, snapshot_config)  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "added.panel_opacity_slider"
PAGE = "desktop"
SUBPAGE = "Panel"
#: the row's drawn label, from the words this page read on 2026-12-24 (`Background opacity`)
ROW = "Opacity"
#: substrings that mark a store key as this control's, so the right one is found rather than guessed
KEY_FILTERS = ("alpha", "opacity", "background")
#: what the row prints at each end of its track, measured on both boxes: `0` with the disc at the left end and
#: `100` with it at the right.  The store keeps a **fraction** (`0.46` while the row read `46`), which is why
#: aiming talks about the printed number and the report keeps both.
SCALE = (0, 100)
#: written by navigation itself, so it must not appear in a "this probe changed nothing" claim
NAVIGATION_KEYS = ("com.system76.CosmicSettings/v1/active_page",)


def store_keys(workflow) -> dict:
    """Every stored key whose name could belong to this control, with its value.

    Read rather than assumed: the config roots hold the key names, and `--set` diffs them to find out which
    one the row writes.  A key that is absent everywhere is a real answer - a default that is not stored.
    """
    found: dict[str, str] = {}
    for root in (CONFIG_ROOT, STATE_ROOT):
        for relative in snapshot_config(root):
            if any(marker in relative.lower() for marker in KEY_FILTERS):
                path = Path(root) / relative
                try:
                    found[f"{root.name}/{relative}"] = path.read_text(encoding="utf-8",
                                                                        errors="replace").strip()[:80]
                except OSError as error:
                    found[f"{root.name}/{relative}"] = f"unreadable: {error}"
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", dest="target", type=int, default=None,
                        help="drag the row towards this value and report where it landed")
    args = parser.parse_args()

    artifacts = RunArtifacts.create("/tmp/opencode/panel-opacity-runs",
                                    metadata={"probe": "panel_opacity_value", "target": args.target})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    # Start from a closed window: a Settings window left open from an earlier run makes the first frame the
    # same picture as the ones after it, which empties every content-change witness.
    workflow.close_settings(item_id=ITEM)
    print(f"=== {ITEM}: the row, its number, its pixels and its store ===")
    try:
        nav = workflow.go_to_page(PAGE, item_id=ITEM)
        print(f"  page {PAGE}: {nav.summary}")
        sub = workflow.open_subpage(SUBPAGE, item_id=ITEM)
        print(f"  sub-page {SUBPAGE}: {sub.summary}")
        reveal = workflow.reveal_word(ROW, item_id=f"{ITEM}.reveal")
        print(f"  reveal {ROW!r}: found={reveal['found']} after {reveal.get('scrolls', 0)} scrolls"
              + ("" if reveal["found"] else f" - {reveal['note']}"))
        if not reveal["found"]:
            print(f"  VERDICT: no such row in reach; the page's last words are "
                  f"{reveal['steps'][-1].get('last_words') if reveal['steps'] else 'unreadable'}")
            return 0

        row = workflow._slider_band(ROW, item_id=ITEM)
        print(f"  row: {row.get('note') or row.get('row_words')!r} band={row.get('band')}")
        if not row.get("found"):
            print(f"  VERDICT: no such row; the page reads {row.get('words')}")
            return 0

        value = workflow.slider_value(ROW, item_id=f"{ITEM}.value", band=row["band"])
        track = workflow.slider_read(ROW, item_id=f"{ITEM}.pixels", band=row["band"], evidence_crop=True)
        print(f"  number: {value.get('value')!r} read by {value.get('by')} "
              f"(row words {value.get('words')!r}{'; ' + value['note'] if value.get('note') else ''})")
        print(f"  pixels: handle {track.get('handle')} fill {track.get('fill')} "
              f"groove {track.get('groove')} ratio {track.get('ratio')}")
        print(f"  store: {store_keys(workflow) or 'no key whose name mentions ' + '/'.join(KEY_FILTERS)}")

        if args.target is None:
            legible = value.get("value") is not None
            print(f"  VERDICT: "
                  f"{('value read - ' + str(value['value']) + ', by ' + str(value['by'])) if legible else 'value unreadable - neither OCR nor the model read a number'}"
                  " (read-only run; nothing was dragged)", flush=True)
            return 0

        # One verb does the aiming here and in the test's restore: `set_slider_value` drags proportionally
        # towards a number and re-reads the row after every move, because the row states no range.  Duplicating
        # that loop in the probe is how the two would drift apart and one of them start lying.
        start = snapshot_config(CONFIG_ROOT)
        aimed = workflow.set_slider_value(ROW, target=args.target, item_id=f"{ITEM}.set",
                                          scale=SCALE, band=row["band"])
        print(f"  aiming: {aimed['steps']}", flush=True)
        final = workflow.slider_value(ROW, item_id=f"{ITEM}.final", band=row["band"])
        print(f"  final value: {final.get('value')!r} (wanted {args.target})", flush=True)
        moved = diff_config(start, snapshot_config(CONFIG_ROOT))
        # Navigation itself writes the settings app's page tracker, so it is excluded here rather than being
        # reported as though this probe had actuated something it did not.
        moved = {kind: [key for key in keys if not any(skip in key for skip in NAVIGATION_KEYS)]
                 for kind, keys in moved.items()}
        print(f"  store diff: {moved}", flush=True)
        verdict = ("set" if aimed.get("reached") else
                   f"aimed, not reached - {aimed.get('note') or 'no reason recorded'}")
        print(f"  VERDICT: {verdict}", flush=True)
        return 0
    finally:
        workflow.close_settings(item_id=ITEM)
        # `passed` either way: the probe's verdict is the line printed above, and this status only says the
        # probe ran to completion - `finalize` accepts passed/failed/unknown, not a measurement label.
        artifacts.finalize(status="passed")
        print(f"  bundle: {artifacts.run_dir}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
