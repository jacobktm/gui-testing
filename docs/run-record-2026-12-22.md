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
report says which method answered.  What that section called "a maximized window is the hard case" was
**not** a measurement limit: Super+Up gives `[1925, 6, 1911, 1190] -> None` because Super+Up is `Focus(Up)`
and the window never resized.  With the right chord, Super+M measures normally - `[2365, 77, 1032, 864] ->
[1920, 32, 1920, 1168]` on 24.04, `[2898, 129, 1032, 940] -> [2560, 32, 1707, 1035]` on 26.04 - so items 12
and 14 assert rather than skip.  See "What the shortcut table said" below.

**The immediacy witness is a screenshot about a second and a half after the toggle**, which is what the
checklist's "immediately" needs.  For the panel the strip's own words are the readable state (`Workspaces
Applications Dec 22, ...` whenever the panel is drawn); for the dock, which is icons, the claim is a pixel
difference between the two stored values and back again.  On 24.04 the panel strip moved when the switch went
`Never` -> `OnOverlap` with a tiled window present, and my first version then compared the wrong pair of
strips on the return leg (`shown` vs `back`, which is 0 px because the state was deliberately restored) and
called that a failure.  It compares the strip before each click with the strip after that same click now.
Measured on 26.04, the dock strip changed by **58372 px** when the switch flipped; the same flip on 24.04
changed it by **0 px** - and that 0 px was **not** a release difference, it was the strip being cropped from
the wrong output (HDMI-A-1 at `[0, 990, 1920, 90]` while the window was tiled on eDP-1 at
`[1925, 38, 1911, 1090]`), which is what "The witness has to be on the same surface as the window" below
fixes.  Either way the precondition has to be established first: a window in the dock's rows, created after
the switch is set.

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
| `com.system76.CosmicPanel.Panel/v1/autohide` | created by a probe, `OnOverlap` | **`Never`** - off, the default.  An earlier version of this table recorded it as left on `OnOverlap`; that was my own probes' and tests' restoring, not the box's state, and both boxes are now reset to `Never` by `scripts/set_autohide_off.py` and by the `autohide_off` fixture |
| `com.system76.CosmicPanel.Dock/v1/autohide` | written while probing | **`Never`**, same reset; the pre-probe state had no such key |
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

## What the shortcut table said, and what the release actually binds

Items 11-14 needed two preconditions that are not Settings switches - tiling, and a maximized window - and I
had the second one wrong for most of the day.  The compositor's own defaults are shipped as a readable file:

    /usr/share/cosmic/com.system76.CosmicSettings.Shortcuts/v1/defaults

It is byte-identical on the 24.04 box (10.17.90.120) and the 26.04 box (10.17.91.235), and neither box has an
override under `~/.config/cosmic/com.system76.CosmicSettings.Shortcuts/v1/`, so what it says is what is bound:

| entry | line | effect on these items |
| --- | --- | --- |
| `(Super, "y") = ToggleTiling` | 85 | the checklist's "enable/disable tiling" - matches the Tiling applet's `Tile current workspace` |
| `(Super, "m") = Maximize` | 89 | **the maximize items 12 and 14 ask for** |
| `(Super, "Up") = Focus(Up)`, `(Super, "Down") = Focus(Down)` | 11-12 | *not* maximize/unmaximize; an earlier version of the harness pressed these for maximize |
| `(Super, "g") = ToggleWindowFloating` | 86 | the applet's `Toggle floating window  Super+G` |
| `(Super, Ctrl, Left/Up) = PreviousWorkspace`, `(Super, Ctrl, Right/Down) = NextWorkspace` | 49-52 | the workspace list is linear: **Up means previous, Down means next**, not "workspace above/below" |

The consequence is the whole of the maximize halves: Super+Up moves focus, the window keeps its size, and the
strip change measured across it was **0 px on both boxes** - a correct measurement of a chord that does
nothing to the window.  The applet popover the user had quoted already said `Navigate windows
Super + arrows`; the harness had `Super+Up` in its chord table anyway.  `WINDOW_SHORTCUTS` now cites this
file, and there is no `Unmaximize` entry, so `maximize_window` and `unmaximize_window` both send Super+M and
each proves its direction by measuring the window's area before and after.

## The witness has to be on the same surface as the window

The dock item on 24.04 failed with `the dock strip at [0, 990, 1920, 90] did not change ... with the window
tiled at [1925, 38, 1911, 1090]: 0 px`.  Those two boxes are on **different outputs**: the first enabled
output on that box is HDMI-A-1 (x 0-1920), while the window is tiled on eDP-1 (x 1925-3836).  The strip was
cropped from the screen the window never touched, so the switch's effect there really is 0 px.  Two fixes:

* `strip_snapshot` now defaults to the output the current window lies on, and `window_output()` lets a test
  name that surface once, before it changes the window's state - which it has to be before, because a
  maximized window has no measurable border to look up;
* the dock's *text* was being read with `panel_band`'s default **top** edge, so one measurement had its pixels
  from the bottom strip and its words from the panel (`Dec 22, 3:32PM` printed as if it were the dock's).
  `panel_band(edge="bottom")` reads the dock's own band.

The panel half that "passed" on 24.04 in that same run is not trustworthy for the same reason: its strip came
from HDMI-A-1 while the window was on eDP-1.

## Why the hostname item could never establish its own precondition

Three separate defects, all on the harness side, all now measurable from the bundle:

1. **The aim was beside the icon.**  System -> About -> `Device name pop-os` carries an **edit pencil**, and
   OCR cannot name an icon, so `edit_row` guessed: the value's centre and points 24-120 px in from the
   content area's right edge.  Measured on the box, those were x = 2790 and 3284-3380; the pencil's ink spans
   **x 3165-3220, centred at 3192, y 310**.  Every candidate missed it.  `edit_row` now scans the band to the
   right of the row's value for ink - columns differing from that band's own modal background colour - and
   aims at the runs it finds, saving them as frame coordinates.
2. **The focus witness was OCR-only, and this page's OCR is unreliable.**  `edit_row` accepted a candidate
   only if the row's band *read* the typed value; on this page OCR misreads the label itself (`Device name`
   reads as `pevice name`), so a click that had genuinely focused the entry was rejected.  Typing into a
   focused entry repaints **3127 px** of the row band, while a label click repaints a hover highlight, so the
   witness is now the band's pixels (`ROW_FOCUS_PX = 600`) with the text as a secondary check.  The
   `page_guard` check is what kept this honest: when the keystrokes went to Settings' **search field**,
   `Hardware model` left the page and the content area read `Toggle magnifier on/off in applet on the panel`,
   which is a search-results page - that is why an earlier "the system never applies the hostname" red was
   withdrawn.
3. **The failure path saved nothing.**  `edit_row` wrote its report only when it succeeded, so every
   "could not establish the entry" skip in the bundle carried no attempt list at all, and the skips could not
   be reviewed against the screenshots.  It now saves an `edit-row-failed` detection with the candidates,
   their x positions, the per-candidate pixel counts, and the ink runs.

## Auto-hide starts off, and the box was left on

`com.system76.CosmicPanel.{Panel,Dock}/v1/autohide` toggles between `Never` (off, always drawn - the default)
and `OnOverlap`, and my probes and tests were restoring `OnOverlap`, so both boxes were found with the
switches on: 24.04 panel and dock `OnOverlap`, 26.04 panel `OnOverlap`.  That is not cosmetic - the setting
decides where the compositor places a tiled window, `[1925, 38, 1911, 1090]` below the panel with auto-hide
off against `[1925, 6, 1912, 1122]` inside its rows with it on, so inheriting the state silently changes the
next run's before-image.  `scripts/set_autohide_off.py` resets both by clicking until the stored value reads
`Never`, and the `autohide_off` fixture in `tests/cosmic-settings/conftest.py` does the same before and after
every auto-hide item; both boxes measured `Never`/`Never` afterwards, and the run started with
`[cosmic] auto-hide values at start: {...'Never', ...'Never'}`.

## Two harness defects that were silencing the items before they could measure anything

Both appeared identically on both boxes, which is what made them recognisable as harness faults:

* `_looks_tiled` looked the window's output up by `on_output`, and only the baseline-diff geometry report
  carried that key - the border report, the accurate one, did not - so every window measured by its own border
  was discarded and the tiling halves skipped with `cannot tell whether the window is tiled: None`.  The
  border report now names its output too;
* `press_pixels = changed(*pair)[0] if all(pair) else None` raised `ValueError: the truth value of an array
  with more than one element is ambiguous`, because a strip crop is a numpy array.  Both files compare through
  one `_pixels(first, second)` helper that says `is not None`.

## Items 11-14 and 36, green on both COSMIC boxes

With the chords, the surface and the pencil fixed, the same nine tests were run twice on each box - once to
get the verdict, once more after the measurements were added to the bundle - and both runs agree:

| box | run | result | panel strip (tiled / maximized) | dock strip (tiled / maximized) |
| --- | --- | --- | --- | --- |
| 10.17.90.120 (24.04) | `20261222T224244Z-8869c4`, `20261222T225228Z-ee5cc6` | 9 passed, 0 failed, 0 skipped | `[1920,0,1920,44]` 22771/22778 px, 3324/3316 px | `[1920,1110,1920,90]` 63355 px, 10857 px |
| 10.17.91.235 (26.04) | `20261222T224346Z-be718a`, `20261222T225330Z-7391c1` | 9 passed, 0 failed, 0 skipped | `[2560,0,1707,44]` 18149/18159 px, 3507/3507 px | `[2560,977,1707,90]` 58376 px, 11034 px |

Each strip pair is taken on the **window's own output** (eDP-1 on both boxes: x 1920 on 24.04, x 2560 on
26.04), and `cosmic-panel` kept one pid across every flip (3091 on 24.04, 3413 on 26.04).  The second run also
wrote each flip into the bundle as `step="flip"` - strip box, output, both pixel counts, the pids and the
window geometry - because a green assertion whose numbers live only in the log is not evidence.

Item 36 measured as follows: the pencil's ink run was **x 3297-3309, centred 3303** on 24.04 and
**x 3620-3627, centred 3624** on 26.04; clicking it and typing repainted **332 px** and **383 px** of the row
band, and `hostnamectl --static` answered `pop-os` -> `pop-os-gt` on both boxes, then back to `pop-os` from the
test's own restore.

**Corrected 2026-12-23, see `docs/run-record-2026-12-23.md`.**  The 26.04 figure is not the pencil: x 3619-3666
is the row's **value text** `pop-os`, and the pencil on that release is at **x 3829-3846, centred 3837**.  The
ink-run locator aimed at the text, and the text is itself clickable, which is why the item passed anyway.  The
24.04 figure is the pencil, because that release lays the row out the other way round.  Two more statements in
this section were written before they were checked: the aims were not separated by an Escape that reached the
compositor (`key("escape")` is a dotool no-op; `key esc` is the name that exists), and the pass is now produced
by the multimodal locator rather than by ink runs.

Final box state after the runs, read back rather than assumed: `Panel/v1/autohide = Never`,
`Dock/v1/autohide = Never`, `hostnamectl --static = pop-os`, `pgrep -x cosmic-settings` empty on both.

## Still not automated

The drag verb is unproven, which holds items 15, 17, 19, 20, 31 and the Sound sliders at
not-automated; items 2-4 need a paired Bluetooth device; item 27-28 need finger events; item 1 cuts the box's
own Wi-Fi link and needs a detached runner; item 30 needs an X11 client with global shortcuts; the
lock-screen half of item 32 needs a measured lock-screen capture.  `docs/cosmic-settings-checklist.md` carries
the per-item verdicts.
