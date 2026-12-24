#!/usr/bin/env python3
"""Which COSMIC controls act on click but only **draw** after the pointer moves?

The user reported this on 2026-12-23 as a property of COSMIC rather than of one app: dropdown boxes and
similar controls do not update the view until the mouse moves a few pixels.  So this sweep runs the same bug
test everywhere it can reach, in the order the workaround is done by hand - click, capture, look, nudge the
pointer, capture, look - and prints a verdict per control:

| verdict | meaning |
| --- | --- |
| `revealed by the click` | no bug for this control |
| **`stale until pointer move`** | **the reported bug**, on this control |
| `never revealed` | the control did nothing, or the probe missed it - a gap, not a product verdict |
| `present before the click` | the probe asked about something already on screen |

Nothing is hard-coded as "a dropdown".  The screen decides: a row is probed when OCR reads a trailing **`>`**
token in it, which is what COSMIC draws on a row that opens something (measured in the 26.04 Date & time page
reading: `Time zone > Time America/Denver`, `First day of week Sunday v >`).  The panel's own indicators are
probed too, with their aims coming from the segmentation candidates in the strip - they are icons, so OCR
cannot name them, and a wrong aim is reported as `never revealed` rather than guessed at.

Two surfaces, because the claim is that the bug spans COSMIC:

1. **Settings pages**: every page's rows that carry a `>`, probed one at a time, with the page rebuilt after
   each probe in case a row navigated instead of opening a list;
2. **the top panel**: the small candidates at the right end of the panel strip.

Artifacts: every stage of every probe is captured (`reveal-before`, `reveal-after-click`, `reveal-after-move`)
plus one `reveal` detection per control holding the changed-pixel counts, the changed boxes and the words that
appeared.  Those pairs of frames are the finding - a bug about drawing has to be looked at.

    .venv/bin/python probes/stale_repaint_sweep.py            # both surfaces
    .venv/bin/python probes/stale_repaint_sweep.py --settings # Settings rows only
    .venv/bin/python probes/stale_repaint_sweep.py --only desktop   # one page, its sub-pages, no panel pass
    .venv/bin/python probes/stale_repaint_sweep.py --panel    # panel indicators only

Runs on the box, in the session environment.  No settings are committed: every opened list is dismissed with
Escape, and a row that navigated is left by going back to the page it came from.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.repaint import summarize_reveal  # noqa: E402
from harness.cosmic.rows import content_box  # noqa: E402
from harness.cosmic.state import run_witness  # noqa: E402
from harness.gui.locate import region_candidates  # noqa: E402
from harness.dotool import key  # noqa: E402
from harness.gui.ocr import find_phrase, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "cosmic.stale_repaint"
#: pages worth sweeping, in the order they are reachable.  A page that will not open is reported and skipped;
#: an unprobed page is a page where the bug was not looked for.
PAGES = ("time", "system", "desktop", "network", "sound", "input", "displays", "appearance")
#: `go_to_page` takes the page **key**, and looks up both the sidebar word to OCR (SIDEBAR_LABELS) and
#: the id the daemon stores (PAGE_IDS).  Passing the sidebar word instead navigates correctly and then
#: fails the witness: measured on 10.17.90.120 on 2026-12-24, `go_to_page("Displays")` clicked the real
#: row, changed 92217 px and made `active_page` read `display`, but compared that against the literal
#: 'Displays' and reported "not reachable".  This sweep's label list did exactly that, so the Displays
#: page - item 17's page - had never been swept at all.
#: sub-pages whose names are measured, from the items that already navigate to them.  They are where the
#: selection rows actually live: the top level of `time` offers `Date & time`, and it is the Date & time
#: page that reads `Time zone > Time America/Denver`.  A sweep that never went in found 0 openable rows on
#: that page - which is what the first run of this probe measured, and it says nothing about the bug.
SUBPAGES = {"time": ("Date & time",), "system": ("About",), "desktop": ("Panel", "Dock"),
            "input": ("Keyboard", "Touchpad")}
#: rows are probed only if they end in this token, which is what COSMIC draws on a row that opens something
OPEN_MARK = ">"
MAX_ROWS_PER_PAGE = 6
MAX_PANEL_CANDIDATES = 6
#: the Settings window measured about 1032x864 on both boxes; anything far smaller is not that window
MIN_WINDOW_AREA = 300_000


def rows_that_open(workflow, box, frame=None):
    """Content-area rows whose line carries an opening marker, with the marker's box as the aim."""
    words = words_in_region(workflow._shoot(ITEM, "verify", "page-words")[0] if frame is None else frame, box)
    marks = [word for word in words if word.word.strip() in (OPEN_MARK, "v", "›") and word.box[0] > box[0]
             + box[2] * 0.3]
    rows = []
    for mark in marks:
        row = [word for word in words
               if abs((word.box[1] + word.box[3] // 2) - (mark.box[1] + mark.box[3] // 2)) < 12
               and word.box[0] < mark.box[0]]
        if not row:
            continue
        label = " ".join(entry.word for entry in sorted(row, key=lambda entry: entry.box[0]))[-40:]
        rows.append({"label": label, "mark": list(mark.box),
                     "aim": [mark.box[0] + mark.box[2] + 4, mark.box[1] + mark.box[3] // 2]})
    # one probe per visible row, left to right
    rows.sort(key=lambda entry: entry["aim"][1])
    unique, seen = [], []
    for entry in rows:
        if any(abs(entry["aim"][1] - other) < 14 for other in seen):
            continue
        seen.append(entry["aim"][1])
        unique.append(entry)
    return unique[:MAX_ROWS_PER_PAGE]


def main() -> int:
    only = set(sys.argv[1:])
    do_settings = "--panel" not in only
    do_panel = "--settings" not in only
    # A bounded follow-up: re-probing one surface is how a suspect row gets resolved, and running the whole
    # sweep again to do that wastes a box's afternoon and changes other pages' state on the way.
    pages = list(PAGES)
    if "--only" in sys.argv:
        pages = [sys.argv[sys.argv.index("--only") + 1]]
        do_panel = False
        print(f"ONLY page {pages[0]}", flush=True)

    artifacts = RunArtifacts.create("/tmp/opencode/stale-repaint-runs",
                                    metadata={"probe": "stale_repaint_sweep",
                                              "cosmic_settings": run_witness(
                                                  "dpkg-query -W -f='${binary:Package} "
                                                  "${Version}\\n' cosmic-settings cosmic-panel "
                                                  "2>/dev/null | tr '\\n' ' '")["answer"]})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    if do_settings:
        # Whatever the last run left on screen - the previous sweep ended with `settings closed=False` and an
        # applet popover open - changes which box the harness thinks is the window.  That is not cosmetic: this
        # run's first attempt measured the Settings window as `[3395, 35, 360, 231]`, which is a popover in the
        # panel, and every aim computed from it lands on the desktop.  So dismiss first, then insist the window
        # is big enough to be the window.
        key("esc")
        time.sleep(0.5)
        key("esc")
        time.sleep(0.8)
        if not workflow.open_settings(item_id=ITEM).success:
            print("SETUP: settings window did not open", flush=True)
            return 1
        box = workflow.window_geometry(item_id=ITEM, phase="setup")
        area = int(box.get("area") or 0)
        if area < MIN_WINDOW_AREA:
            print(f"SETUP: the window measured {box} - area {area} < {MIN_WINDOW_AREA}, which is a popover "
                  f"or a fragment rather than the Settings window. Closing and reopening once.", flush=True)
            workflow.close_settings(item_id=ITEM)
            key("esc")
            time.sleep(1.0)
            workflow.open_settings(item_id=ITEM)
            box = workflow.window_geometry(item_id=ITEM, phase="setup")
            area = int(box.get("area") or 0)
            if area < MIN_WINDOW_AREA:
                print(f"SETUP: still {box} after reopening - stopping, because aiming at a box that is not "
                      f"the window produces verdicts about the desktop, not about Settings", flush=True)
                return 1

    results = []
    if do_settings:
        for page in pages:
            nav = workflow.go_to_page(page, item_id=ITEM)
            if not nav.success:
                # Say what the sidebar did read, so an unreachable page is reviewable rather than a mystery:
                # on 26.04 this probe reported `sidebar label 'display' not readable` for two pages, and the
                # only way to tell a scrolled sidebar from a renamed page is the word list.
                frame, _ = workflow._shoot(ITEM, "verify", f"sidebar-{page}")
                # Same sidebar region `go_to_page` reads: the left quarter of the window.
                x, y, width, height = workflow.window
                side = [x, y, int(width * 0.24), height]
                words = words_in_region(frame, side)
                print(f"PAGE {page}: not reachable ({nav.summary}); sidebar words: "
                      f"{[entry.word for entry in words][:20]}", flush=True)
                continue
            surfaces = [(page, None)] + [(f"{page} > {sub}", sub) for sub in SUBPAGES.get(page, ())]
            for name, subpage in surfaces:
                if subpage:
                    # Whatever the last probe left open (an option list, a popover) hides this row, and a row
                    # that is hidden is not a row that is missing.
                    key("esc")
                    time.sleep(0.6)
                    opened = workflow.open_subpage(subpage, item_id=ITEM)
                    if not opened.success:
                        print(f"PAGE {name}: sub-page not opened ({opened.summary})", flush=True)
                        continue
                box = content_box(workflow.window)
                # The page baseline: opened, dismissed, nothing expanded.  Each probe compares against this
                # rather than against its own pre-click frame, so a section that was already expanded when the
                # probe arrived is reported as `present before the click` - a precondition failure of the
                # probe - instead of `never revealed`, which would read like a control that does nothing.
                baseline = workflow._shoot(ITEM, "verify", "page-baseline")[0]
                box = content_box(workflow.window)
                rows = rows_that_open(workflow, box, baseline)
                print(f"PAGE {name}: {len(rows)} rows carry an opening marker", flush=True)
                for entry in rows:
                    report = workflow.reveal_at(entry["aim"][0], entry["aim"][1], item_id=ITEM,
                                                control=f"{name}: {entry['label']}",
                                                baseline_frame=baseline)
                    report["page"] = name
                    results.append(report)
                    # the probe may have navigated instead of opening a list; put the surface back
                    frame, _ = workflow._shoot(ITEM, "verify", "page-check")
                    gone = not find_phrase(words_in_region(frame, content_box(workflow.window)),
                                          entry["label"].split()[-1],
                                          region=content_box(workflow.window))
                    if gone or workflow.page != page or workflow.subpage != (subpage or None):
                        workflow.go_to_page(page, item_id=ITEM)
                        if subpage:
                            workflow.open_subpage(subpage, item_id=ITEM)
                        # a rebuilt page needs a rebuilt baseline, or every later probe compares a fresh page
                        # against a stale one and reports its own navigation as an affordance
                        baseline = workflow._shoot(ITEM, "verify", "page-baseline")[0]

    if do_panel:
        if not workflow.outputs:
            workflow._layout(ITEM)
        # The strip has to be read on the output the window is on, which is a measurement, not a guess -
        # `self.window` is a [x, y, w, h] box and carries no output name.
        window_output = workflow.window_output(item_id=ITEM)
        band = workflow.panel_band(item_id=ITEM, evidence=True, output=window_output)
        print(f"PANEL band on {band.get('output')} reads: {(band.get('text') or '')[:80]!r}", flush=True)
        if band.get("box"):
            x, y, width, height = band["box"]
            right = [x + int(width * 0.55), y, int(width * 0.45), height]
            frame, _ = workflow._shoot(ITEM, "verify", "panel-strip")
            candidates, _sheet = region_candidates(frame, right, scratch_tag="panel-indicators")
            print(f"PANEL: {len(candidates)} candidates in the right {right}", flush=True)
            panel_baseline = frame
            for candidate in candidates[:MAX_PANEL_CANDIDATES]:
                report = workflow.reveal_at(candidate["x"], candidate["y"], item_id=ITEM,
                                            control=f"panel icon at x={candidate['x']}",
                                            baseline_frame=panel_baseline)
                report["surface"] = "panel"
                results.append(report)
                time.sleep(0.5)

    print("\n==== VERDICTS ====", flush=True)
    for entry in results:
        after_click = entry.get("after_click", {})
        after_move = entry.get("after_move", {})
        print(f"  {entry.get('control')!r}: {entry.get('verdict')} "
              f"| click {after_click.get('changed_px')}px/{len(after_click.get('new_words', []))}w "
              f"| move {after_move.get('changed_px')}px/{len(after_move.get('new_words', []))}w", flush=True)
    grouped = summarize_reveal(results)
    print("\nBY VERDICT:", flush=True)
    for verdict, controls in sorted(grouped.items()):
        print(f"  {verdict}: {len(controls)} -> {controls}", flush=True)
    stale = grouped.get("stale until pointer move", [])
    print(f"\nSTALE-UNTIL-MOVE CONTROLS: {len(stale)}", flush=True)
    for control in stale:
        print(f"  BUG: {control}", flush=True)

    if do_settings:
        # An applet popover opened from the panel is not closed by the rows' Escape, and a window with a
        # popover over it does not close the way an empty one does (the first run reported
        # `settings closed=False, 313119 px still different from baseline`).
        key("esc")
        time.sleep(0.5)
        key("esc")
        time.sleep(0.8)
        closed = workflow.close_settings(item_id=ITEM)
        print(f"CLOSED settings: {closed.success} {closed.summary}", flush=True)
    return 0 if stale else 2


if __name__ == "__main__":
    raise SystemExit(main())
