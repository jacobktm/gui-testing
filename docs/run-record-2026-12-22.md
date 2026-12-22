# Run record: 2026-12-22 - the COSMIC Settings suite exists, and runs

Everything here was measured on `system76@10.17.90.120` (Pop!_OS 24.04, COSMIC, `cosmic-settings
1.12.0`, frame 3840x1200: HDMI-A-1 100% at 0,0 and eDP-1 200% at 1920,0).  Nothing in this document
was run on the dev workstation: the workstation gate in `conftest.pytest_configure` refuses to run a
session on a `192.168.*` box, and the offline test packages that used to be run there are run on the
lab boxes instead.

## What landed

| area | file | what it is |
| --- | --- | --- |
| workflow layer | `workflows/cosmic_settings/settings.py` | `open_settings`, `go_to_page`, `open_subpage`, `act`, `content_words`, `panel_snapshot`, `panel_band`, `type_into`, `enable_tiling`, `drag`.  Navigation is by OCR word address; the verdict is always system state - a witness command, a config diff, or `active_page` |
| capability gate | `harness/cosmic/capability.py` | desktop is COSMIC, compositor reachable, `cosmic-settings`/`cosmic-randr`/`cosmic-screenshot`/`dotool`/`tesseract` present, at least one enabled output.  `tests/cosmic-settings/conftest.py` turns a `ok: False` into one skip with the reason, so the 22.04 box reports "cannot run" instead of thirty tests that clicked nothing |
| suite | `tests/cosmic-settings/` | 5 files, 13 tests: power mode, appearance mode, panel auto-hide, time format, hostname |
| evidence guard | `harness/artifacts/store.py` | `save_detection`/`save_state` now name the JSON path of an unserializable field (`$.ocr_line[2]`) instead of raising `TypeError` from inside the report writer |
| offline tests | `tests/test_artifact_payloads.py` | 5 checks for that guard, run on the lab boxes |
| provenance | `conftest._code_digest` | every run bundle records a sha256 over the harness, handlers, workflows, scripts, tests and config files, plus `git` when the checkout is a clone |

`PROGRAMS` gained `cosmic-settings` and `pytest.ini` gained the `cosmic_settings` marker.  Deploy to
the lab boxes is now `rsync -a -c` (checksum), not plain `rsync -a`.

## The offline suites, on the two COSMIC boxes

```
10.17.90.120  (24.04, Python 3.12.3)  92 passed in 47.6 s   - test_*.py only, no desktop work
10.17.91.235  (26.04, Python 3.14.4)  87 passed (before the artifact-payload tests were written)
```

`scripts/check_imports.py` binds 111 files on the 24.04 box.

## The live batch, as it actually went

| run | tests | result | what it taught |
| --- | --- | --- | --- |
| batch 1, `20261222T183241Z-fd12ef` | 9 | 1 passed, 4 failed, 4 errors | one systemic bug: the workflow saved raw `Word` records into evidence (`ocr_line: [Word, Word]`) and every item died in `json.dumps`.  The exception named no field, so four call sites had to be found by reading code |
| batch 2, `20261222T184119Z-9a02c7` | 9 | 4 passed, 4 failed, 1 skipped | power mode green; the panel strip changed 0 px when auto-hide was toggled on an empty desktop; `hostnamectl` never moved; the panel clock ignored the 24-hour toggle |
| batch 3, on disk as `/tmp/cosmic_batch3.log` | 13 | **8 passed, 3 failed, 2 skipped, not_run 0** | the two hostname failures were my unpacking bug, not the product; the panel-clock failure is a real finding; both skips are measured gaps |
| hostname re-run after the fix | 3 | 2 passed, 1 failed | the field takes text (row changed 9208 px while typing); the system still answers `pop-os` |

## Scope: what this harness does not test, and why

The harness takes its scope from the checklists it is given - `system76-power/TESTING.md` and
`cosmic-settings/TESTING.md` - so an observation only becomes a test when a checklist item, or a regression
probe of one, can carry it.  The panel applet disagreement in finding 5 is the clearest case of a real
observation that stays out: the applet is `cosmic-applets`, which publishes no checklist.  It is written up
here with its measurements so nothing is lost, and when that repo gets a framework of its own, the
`pactl set-sink-mute` plus per-output pixel-delta witness is the starting point - it needs no new machinery.

## Findings, and what they are worth

Numbers are from `10.17.90.120` (24.04) unless the 26.04 box is named.  Where a claim is waiting on a
re-run it says so, rather than keeping a conclusion that measurement has since undermined.

1. **The top panel clock does not follow the 24-hour switch - on 24.04.**  `act("24-hour time")` wrote
   `com.system76.CosmicAppletTime/v1/military_time`, and the Settings preview changed in the same capture
   (`December 22, 2026 11:47AM` -> `December 22, 2026 11:47`), but the panel band read `Workspaces
   Applications Dec 22, 12:15PM` at 2 s, 20 s and 45 s after the click.  The same test **passed** on
   10.17.91.235 (26.04), where the panel clock did change to 24-hour format, so this reads as a 24.04 fault
   rather than a general one.  Checklist item 32 claims the panel follows, and
   `test_the_top_panel_clock_follows_the_toggle` keeps the three timed readings in its message.
2. **The hostname finding was mine, not the product's.**  The earlier writeup - the field takes text and the
   system never applies it - was wrong.  Clicking the `Device name pop-os` row's **label** opens no entry:
   the keystrokes go to Settings' **search field**, and the content area becomes search results.  The runs
   had recorded exactly that without it being read that way - the row band changed by 9208 px while typing
   and read back `ec ae |` on 24.04 and `Toggle magnifier on/off in applet on the panel e Ye` on 26.04.
   `edit_row` now reaches the entry through the row's own edit affordance and only accepts an aim whose
   typing appears **in the row's own text while the page is still About**.  Item 36's verdict waits on that
   re-run.
3. **Tiling is a compositor shortcut, not a Settings switch - and the first conclusion about items 11-14 was
   wrong.**  Desktop -> Window management really has no tiling control (its words: `Super key action /
   Floating windows / Window controls / Show active window hint / Focus navigation follows cursor / Focus
   delay / Cursor ...`), but that page is not where tiling lives: **Super+Y** toggles it, and the panel's own
   Tiling applet confirms the surface (`Tile current workspace`, `New workspace behavior: Tiled | Floating`,
   `Toggle floating window  Super+G`, `Window management settings...`).  Measured on both COSMIC boxes:

   | box | floating window | after Super+Y | after Super+Y again |
   | --- | --- | --- | --- |
   | 10.17.90.120 (24.04) | `[2365, 77, 1032, 864]` | `[1925, 38, 1911, 1090]` | back to floating |
   | 10.17.91.235 (26.04) | `[2898, 129, 1032, 940]` | `[2565, 39, 1698, 1030]` | back to floating |

   It is a toggle, and it writes **no config key** under `~/.config/cosmic` or `~/.local/state/cosmic`, so
   the window's box is the only witness - which is why measuring that box reliably matters, in finding 6.
4. **Auto-hide's value toggles between `Never` (off, the default) and `OnOverlap` (on), and *when* it is set
   changes what the window does.**  With `OnOverlap` a tiled window takes the panel's own rows (`[1925, 6, 1912, 1122]`); with `Never`
   the same shortcut leaves it below the panel (`[1925, 38, 1911, 1090]`).  So toggling the switch while the
   window is already tiled moves the panel strip by 0 px, and the checkbox's "takes effect immediately" has to
   be measured in the order the checkbox states it: set the switch, then tile.
   `probes/autohide_order_matters.py` measures that pair on both boxes.  **The switches have to be off before
   an auto-hide item runs**, and they were left on by this work: both were found at `Never` at the start of
   the day, and my probes and tests restored `OnOverlap`, which is not the default.  They are now reset by
   `scripts/set_autohide_off.py` and by the `autohide_off` fixture in the suite, which puts both keys back to
   `Never` before and after every auto-hide item.
5. **The panel's volume applet disagrees between outputs; it belongs to another repo.**  On 10.17.90.120 the
   applet on HDMI-A-1 draws a muted speaker while the one on eDP-1 draws an unmuted one, with `pactl`
   reporting `Mute: no` for the default sink, and muting that sink moved **both** strips by 0 px.  Not
   automated here: the applet is `cosmic-applets`, which publishes no checklist.  Its reproduction, what was
   measured, what stays open and the witness design for its own framework are in
   [cosmic-applets: volume applet](cosmic-applets-volume-applet.md).

6. **Measuring the window is its own problem.**  A frame diff against a stale desktop reported a window at
   `[1676, 35, 1920, 1200]`, taller than the 1200-pixel frame, and a scan for the window's straight border
   saw a floating window fine (`[2365, 77, 1032, 852]`) but reported **no window** for a tiled one, because a
   window that fills an output has no border inside it.  `window_geometry` now measures the region that
   differs from the desktop frame captured just before Settings was opened, one output at a time, and reports
   `covers_top` / `covers_bottom`: whether the window reaches the strip the panel or dock is drawn on, which
   is what items 11-14 actually ask.
7. **Two of the checklist's controls are not on the page the checklist implies.**  There is no seconds switch
   on Date & time (words: `Time zone / 24-hour time / First day of week / Date & time applet`), and the Date
   & time, About and Panel controls all live **one level below** the sidebar pages, which are card lists.  The
   first probe batch asked those pages for `24-hour time`, `Hostname` and `Automatically hide panel` and found
   none of them.  The `Date & time applet` row is where the seconds and date-on/off switches most likely live,
   and that page has not been read yet.

## The second batch: tiling as a state, and two bugs that were mine

Run 20261222T214012Z-950d9f and its follow-ups, on both COSMIC boxes.

**Tiling is session state with no config key, and a chained run inherits it.**  The first chained run of the
panel and dock items reported `Super+Y: window [1925, 6, 1911, 1190] -> [1925, 6, 1911, 1190]` - the shortcut
"does nothing" - and skipped the dock items on that.  It was not the product: the previous test had left the
session tiled, so the press turned tiling **off** into a state that measured the same box.  `set_tiling` now
reads the state instead of pressing and hoping: a window is treated as tiled when its box covers at least
`TILED_WIDTH_FRACTION` (0.9) of its output's width, measured at 1911/1920 px on 24.04 and 1706/1707 on 26.04
against 1032 px for a floating window of the same app, so the two states are nowhere near the line.  Cleanup
restores tiling by state for the same reason.

**A whole-output bounding box is not a window.**  The first geometry witness took the box around every pixel
that differed from the desktop captured before Settings opened, and returned `[1925, 9, 1910, 1180]` in a
1920x1200 output - the panel clock had ticked, and one changed digit at the top plus one at the bottom span
the screen.  `window_geometry` now tries the window's own border first (the accurate measurement:
`[2365, 77, 1032, 852]` floating on 24.04, `[2898, 129, 1032, 940]` on 26.04) and falls back to the baseline
diff, counting only columns and rows where at least `DENSE_FRACTION` (0.4) of the pixels changed.  Every
report says which method answered.  A maximized window is still the hard case: it has no border inside its
own output, and Super+Up on 24.04 gave `[1925, 6, 1911, 1190] -> None`, so the geometry-gated parts of items
12 and 14 skip with that number rather than assert on it.

**The immediacy witness is a screenshot about a second and a half after the toggle**, which is what the
checklist's "immediately" needs.  For the panel the strip's own words are the readable state (`Workspaces
Applications Dec 22, ...` whenever the panel is drawn); for the dock, which is icons, the claim is a pixel
difference between the two stored values and back again.  On 24.04 the panel strip moved when the switch went
`Never` -> `OnOverlap` with a tiled window present, and my first version then compared the wrong pair of
strips on the return leg (`shown` vs `back`, which is 0 px because the state was deliberately restored) and
called that a failure.  It compares `hidden` vs `back` now.  Measured on 26.04, the dock strip changed by
**58372 px** when the switch flipped; the same flip on 24.04 changed it by **0 px**, which is the kind of
release difference the item exists to catch - and which only means anything with a window in the dock's rows,
so the precondition gate comes first.

**The About page's edit affordance, and why the earlier hostname "finding" was mine.**  The user's
description matches the measurements: clicking the `Device name pop-os` row's label puts the caret in
Settings' search field, so the content area becomes search results.  `edit_row` therefore accepts an aim only
when the row's **own text** changes to the typed value while a guard phrase (`Hardware model`) stays on
screen, and everything else is recorded as an attempt.  On 24.04 the run of that verb tried its candidates and
found none that satisfied the row, so item 36 skipped with the candidate list - a locator gap, not a product
verdict, and the earlier red is withdrawn.  The probe `probes/about_edit_affordance.py` exists to read the
row's geometry (word boxes, the row's band, a click's effect) so the affordance can be found by measurement
rather than guesswork.

## Box state, checked after the probing

Probing *did* change this box, and the changes were reverted with witnesses:

| key | during probing | now |
| --- | --- | --- |
| `com.system76.CosmicTheme.Mode/v1/is_dark` | an Appearance probe clicked **Light** (the box had no `is_dark` key at all, so it was on the dark default) | `true`, dark - restored by clicking `Dark` and reading the key back |
| `com.system76.CosmicAppletTime/v1/military_time` | written by probes and by a failed test that skipped its revert | `false` |
| `com.system76.CosmicPanel.Panel/v1/autohide` | created by a probe, `OnOverlap` | still `OnOverlap`; the pre-probe state had no such key, and the file is recorded here rather than quietly deleted, because a running applet may rewrite it |
| `hostnamectl --static` | `pop-os-gt` was typed into the field, never applied | `pop-os` |
| `cosmic-settings` | running | not running (`pgrep -x cosmic-settings` empty) |

The lesson is written into the tests, not just here: `test_appearance_mode.py` reads the stored mode
before clicking and asserts the revert, and the time and hostname tests restore in `finally` without
asserting, so a failure cannot leave the box on a different theme, clock or hostname.

## A deploy that silently ran old code

Batch 1 died on a bug that had already been fixed in the checkout.  `rsync -a` compares mtimes and
sizes, and a file written earlier on the box than in the checkout is skipped: the box kept running the
old `harness/artifacts/store.py` (grep: 0 occurrences of the new helper) while the checkout said the
fix existed.  Two changes: deploys use `rsync -a -c`, and `_ensure_run` records `code_digest` - a
sha256 over every `.py` under `harness/`, `handlers/`, `workflows/`, `scripts/` and `tests/`, plus
`conftest.py`, `pytest.ini`, `pyproject.toml`, `setup.sh`, `pytest.sh` - so a bundle can be compared
against a checkout after the fact.

## Still not automated

The drag verb is unproven, which holds items 15, 17, 19, 20, 31 and the Sound sliders at
not-automated; there is no maximize verb, which holds items 12 and 14; items 2-4 need a paired
Bluetooth device; item 27-28 need finger events; item 1 cuts the box's own Wi-Fi link and needs a
detached runner; item 30 needs an X11 client with global shortcuts; the lock-screen half of item 32
needs a measured lock-screen capture.  `docs/cosmic-settings-checklist.md` carries the per-item
verdicts.
