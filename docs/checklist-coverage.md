# Checklist coverage

Every applicable item in the upstream test checklist
([`system76-power/TESTING.md`](https://github.com/pop-os/system76-power/blob/master/TESTING.md))
maps to exactly one test, and every test maps back to an item. This page is that
mapping, so a run report can be read as "here is what the checklist says, here is
the test that proved it, here is the evidence the test kept".

Collection count: **53 items** for `./pytest.sh system76-power`
(`tests/system76-power/`: 23 in `test_cli_full.py`, 24 in `test_gui_profile.py`,
5 in `test_brightness.py`, 1 in `test_perf_profile.py`).

## CLI checklist

| Checklist item | Test | Item id recorded in the bundle |
|---|---|---|
| Power profiles can be queried and set | `test_cli_full.py::test_power_profiles_can_be_queried_and_set` | `cli.power_profiles_can_be_queried_and_set` |
| Switchable graphics can be queried (`switchable` / `not switchable`) | `test_cli_full.py::test_laptop_switchable_graphics_can_be_queried` | `cli.laptop_switchable_graphics_can_be_queried` |
| Discrete graphics power state can be queried and set | `test_cli_full.py::test_graphics_power_query_set` | `cli.graphics_power` (guarded item - see [Testing Discrete GPU Power](graphics-power-off.md)) |
| Integrated → NVIDIA | `test_graphics_transition[integrated_to_nvidia]` | `cli.graphics_transition.integrated_to_nvidia` |
| Integrated → Hybrid | `test_graphics_transition[integrated_to_hybrid]` | `cli.graphics_transition.integrated_to_hybrid` |
| Integrated → Compute | `test_graphics_transition[integrated_to_compute]` | `cli.graphics_transition.integrated_to_compute` |
| NVIDIA → Integrated | `test_graphics_transition[nvidia_to_integrated]` | `cli.graphics_transition.nvidia_to_integrated` |
| NVIDIA → Hybrid | `test_graphics_transition[nvidia_to_hybrid]` | `cli.graphics_transition.nvidia_to_hybrid` |
| NVIDIA → Compute | `test_graphics_transition[nvidia_to_compute]` | `cli.graphics_transition.nvidia_to_compute` |
| Hybrid → Integrated | `test_graphics_transition[hybrid_to_integrated]` | `cli.graphics_transition.hybrid_to_integrated` |
| Hybrid → NVIDIA | `test_graphics_transition[hybrid_to_nvidia]` | `cli.graphics_transition.hybrid_to_nvidia` |
| Hybrid → Compute | `test_graphics_transition[hybrid_to_compute]` | `cli.graphics_transition.hybrid_to_compute` |
| Compute → Integrated | `test_graphics_transition[compute_to_integrated]` | `cli.graphics_transition.compute_to_integrated` |
| Compute → NVIDIA | `test_graphics_transition[compute_to_nvidia]` | `cli.graphics_transition.compute_to_nvidia` |
| Compute → Hybrid | `test_graphics_transition[compute_to_hybrid]` | `cli.graphics_transition.compute_to_hybrid` |

The twelve transitions are the edges of `GRAPHICS_CHAIN_ORDER`
(`workflows/system76_power/graphics_transitions.py`), a closed circuit in which
every directed pair appears exactly once. It is rotated at collection time to
start from the mode the machine is actually in, which is why the run needs no
priming transition and no extra reboot (see
[Reboot Handling](reboot-handling.md)). Every edge is therefore present in every
run, whichever mode the machine starts in.

## GNOME Shell checklist

| Checklist item | Test | Item id recorded in the bundle |
|---|---|---|
| Power profile can be switched, and the dots are correct | `test_gui_perf_profile_transition[…]` × 6 (every ordered pair of the three profiles, `PERF_PROFILE_CIRCUIT`) + `test_detect_power_profile`, `test_open_power_settings` | `gui.power_profile_transition.<src>_to_<tgt>`, `gui.power_profile_detect` |
| A power profile change from the CLI is reflected in the extension | `test_cli_profile_reflected[…]` × 6, aggregated by `test_cli_profile_reflected_in_extension` and `test_cli_profile_change_reflected_in_extension` | `cli.profile_reflected.<src>_to_<tgt>`, `cli.profile_reflected` |
| Switching to balanced with brightness maxed drops brightness to 50% | `test_brightness_balanced_max` | `brightness.balanced_max` |
| Switching to battery with brightness maxed drops brightness to 10% | `test_brightness_battery_max` | `brightness.battery_max` |
| Switching to balanced with brightness minimized leaves it alone | `test_brightness_balanced_min` | `brightness.balanced_min` |
| Restarting the daemon with a balanced default leaves brightness alone | `test_brightness_daemon_restart` | `brightness.daemon_restart` |
| After a reboot, brightness is what it was | `test_brightness_preserved_across_reboot` | `cli.brightness_restart` (the workflow's id, kept for continuity with earlier bundles) |
| Integrated → NVIDIA, GUI | `test_gui_graphics_transition[integrated_to_nvidia]` | `gui.graphics_transitions` |
| Integrated → Hybrid, GUI | `test_gui_graphics_transition[integrated_to_hybrid]` | `gui.graphics_transitions` |
| Integrated → Compute, GUI | `test_gui_graphics_transition[integrated_to_compute]` | `gui.graphics_transitions` |
| NVIDIA → Integrated, GUI | `test_gui_graphics_transition[nvidia_to_integrated]` | `gui.graphics_transitions` |
| NVIDIA → Hybrid, GUI | `test_gui_graphics_transition[nvidia_to_hybrid]` | `gui.graphics_transitions` |
| NVIDIA → Compute, GUI | `test_gui_graphics_transition[nvidia_to_compute]` | `gui.graphics_transitions` |
| Hybrid → Integrated, GUI | `test_gui_graphics_transition[hybrid_to_integrated]` | `gui.graphics_transitions` |
| Hybrid → NVIDIA, GUI | `test_gui_graphics_transition[hybrid_to_nvidia]` | `gui.graphics_transitions` |
| Hybrid → Compute, GUI | `test_gui_graphics_transition[hybrid_to_compute]` | `gui.graphics_transitions` |
| Compute → Integrated, GUI | `test_gui_graphics_transition[compute_to_integrated]` | `gui.graphics_transitions` |
| Compute → NVIDIA, GUI | `test_gui_graphics_transition[compute_to_nvidia]` | `gui.graphics_transitions` |
| Compute → Hybrid, GUI | `test_gui_graphics_transition[compute_to_hybrid]` | `gui.graphics_transitions` |
| A switchable-graphics change from the CLI is reflected in the extension | `test_cli_graphics_reflected_in_extension` + `test_detect_graphics_mode` | `cli.graphics_transition` (aggregate), `gui.graphics_mode_detect` |

The GUI transition tests drive the same phase machine as the CLI ones - the mode
is changed by clicking the panel instead of by `system76-power graphics <mode>`,
and both then verify visually - so the two sets cannot drift in what they claim
to have proven. Both skip rather than fail when they do not apply, which is what
"not applicable" means in a run report.

Two different gates apply to two different halves, and conflating them would
either drop applicable checks or keep inapplicable ones:

- **Hardware switchability** - `probe_switchable()`, asked through
  `system76-power graphics` - gates the transition machinery itself
  (`_transition_skip_result`, called by both chains). A machine that does not
  switch skips all 24 transitions: the 12 CLI ones directly, the 12 GUI ones
  because a mode cannot be clicked into existence.
- **The flavor's graphics UI** - `PlatformFlavor.supports_graphics_switching()`,
  asked by `_supports_graphics_ui()` - gates the 12 GUI transitions only
  (`pytest.skip("no graphics-switching UI on this flavor")`). Pop!_OS 24.04 -
  COSMIC - returns `False` there while its hardware *is* switchable, so a
  24.04 run skips 12 items and still runs the 12 CLI transitions; only
  `test_detect_graphics_mode` runs without requiring the visual read.

That split is deliberate: "the desktop has no panel that shows the mode" says
nothing about whether the mode can be changed, and treating it as if it did would
drop 12 checklist items on a machine where every one of them applies. It is also
why adding a release never means editing these tests - the flavor declares the
capability, the hardware declares the switchability.

How a skip should look in the bundle, and how to tell it from a check that
quietly verified nothing:

- `test_report.txt` has a `Skipped:` section naming the test and the reason
  (`not switchable`, `no graphics-switching UI on this flavor`, ...);
- the item's entry is `[SKIPPED]`, not `[UNKNOWN]`;
- an item that is neither passed, failed, nor skipped is listed under
  `Evidence with no passing verdict behind it`, and that list - not the pass
  count - is what says whether a run proved the checklist or merely ran tests.

A capability skip is a normal outcome, not a soft failure: on Pop!_OS 24.04 the
12 GUI transitions skip on purpose, and a run that reported them as unresolved
would look like it had verified nothing.

## Target status: what has actually been run, where

Coverage claims are only as good as the machine they were measured on, so this is the
running record per release, with the artifact that backs each line.

| target | status | evidence |
| --- | --- | --- |
| Pop!_OS 22.04 (GNOME, X11) | **run, complete** | run `20261211T213624Z-7c6a51`: 53/53 items with a verdict, 0 unresolved, bundle audited by `scripts/audit_bundle.py` |
| Pop!_OS 24.04 (COSMIC) | **run, complete** | run `20261221T171445Z-ac3976`: 41 items - 39 passed, 2 failed (`cli.graphics_power`, `cli.graphics_transition.pre_power`, one product fault: `graphics power off` wedges the daemon and leaves kernel workers in D state); 78 tests with `not_run: 0` across **15 boots**; audit reports 196 evidence files, 0 missing, 0 flagged. See `docs/run-record-2026-12-21.md` |
| Pop!_OS 26.04 (COSMIC) | **run, complete** | run `20261221T182038Z-004ef6`: 42 items - 37 passed, 5 failed; 84 tests - 67 passed, 4 failed, 13 skipped, **not_run 0** across **13 boots**; audit reports 196 evidence files, 0 missing, 4 flagged. Failures: the `graphics power off` wedge (`cli.graphics_power`, `cli.graphics_transition.pre_power`) and, new to 26.04, every `->integrated` transition ending in **compute** mode (`hybrid_to_integrated` before=hybrid after=compute; same for nvidia and compute). Preflight measured `os_id=pop-26.04 flavor=popos`, 2560x1600 frame vs 1707x1067 click space at 1.5x. See `docs/run-record-2026-12-21.md`. **Post-rebuild re-run** `20261225T063640Z-4e05f3`: the every-`->integrated`-ends-in-**compute** finding held on the rebuilt box too (three transitions, rc=0, two query confirmations each — two installations now, so it is not a box artifact), the `graphics power off` wedge did **not** recur, and the remaining red is now fully triaged as **this harness's gap, not the product's**: the checklist validates a profile change **through the panel applet**, and on 26.04 the harness's stored clicks (x 0.955) toggle a Do-Not-Disturb style menu — the frames' "notification panel" — while the applet holding the Battery/Balanced/High-Performance rows hangs off the **battery icon** (norm 0.9627). Mapped by click+frame-diff, rows measured with the daemon as witness (Battery 0.090..0.120, Balanced 0.130..0.150, High Performance 0.160..0.190), new `pop-26.04` flavor + `Coords.POP_26`; the sweep gate's frame-vs-primary normalization bug (`menu_box`) fixed on the way. **Then green through the applet itself:** stored coordinates validated by effect 3/3 against the daemon (`~/logs/pop26-validate.log`), and `tests/system76-power/test_gui_profile.py` at digest `fa1b2d32` — bundle `20261225T132123Z-a7f8d2` — **11 passed, 1 failed, 12 skipped**, the skips being the graphics rows this applet does not have (`supports_graphics_switching()` False, so those items stay CLI-covered on 26.04 rather than claimed as GUI-verified). The one failure was reading the applet back, not driving it: `crop_active_display()` could not resolve the active display on a two-output box, fixed by cropping the output at the layout origin (where COSMIC draws the tray and its menus) with the guess logged, and that item then passed, reading `balanced` on its first attempt (bundle `20261225T160416Z-949853`). So the checklist's "change the profile in the **panel applet**" items are witnessed on 26.04 through the applet.  Two things from that run owe recording: it split **3 product
failures** (every `->integrated` transition ending in compute, again) from **9 of the harness's own making** - a
row fraction measured on a 1440 px output applied to a 1067 px one, with the run's own log showing the daemon
never moved.  And bundle `20261225T234511Z-4bf292` is **discarded**: a manual sweep of mine was clicking the same
desktop and switching profiles while it ran, and its verdict table came out looking perfectly normal - which is
why `recovery.suite_is_running()` now stands in front of `pytest.sh`, the preflight, the row measurer and
`deploy.sh`.  On this box the applet items need **one enabled output** (HDMI-A-1 at scale 1, `cosmic-randr
disable eDP-1`): with two, which output COSMIC normalizes a normalized click against moved between sessions, and
the applet's rows are not the same geometry on the 1.5x panel - a sweep of y 0.08..0.30 there found **no row at
all**.  See `docs/run-record-2026-12-25.md`.  **Then clean, on that arrangement:** run
`20261226T000157Z-6a6f54` at digest `c87129ab` - **37 passed, 3 failed, 13 skipped, `not_run: 0`** over 53 items,
one boot.  Every applet item passed in the full suite, including all six
`test_gui_perf_profile_transition` halves and `test_cli_profile_change_reflected_in_extension`, so the nine
failures that run's predecessor had from the click-space/output mismatch are gone - which is the confirmation
that they were the harness's, not the product's.  The three that remain are the product finding, witnessed three
times over in the same run: `verify: current='compute' target='integrated' match=False` for
`hybrid_to_integrated`, `nvidia_to_integrated` and `compute_to_integrated`, with the pre-reboot persisted state
reading `'phase': 'rebooting', 'current': 'integrated'` - the transition is **accepted and read back before the
reboot**, and the box comes up in compute. |

The 26.04 failure is the same fault as the 24.04 one, so the two runs corroborate
each other rather than adding a second problem: `docs/cosmic-platform.md` carries the
journald sequence for both, including the `systemctl list-jobs` output that shows the
harness's own display-manager restore unit queued behind the wedged daemon.

The commands queued for the first 26.04 box, in order, all from this repository:

```bash
./pytest.sh --setup-only          # over ssh -tt, so the GUI session is reachable
sudo /usr/local/libexec/gui-testing-privileged kernel-guard status
python3 scripts/gui_preflight.py  # session, surface size, click surface, AT-SPI presence
python3 scripts/measure_menu_rows.py --y0 0.12 --y1 0.21 --step 0.045
./pytest.sh                       # expect 41 run / 12 [SKIPPED] on a COSMIC desktop
python3 scripts/audit_bundle.py <run-dir>
```

The expectation of 41 run / 12 skipped is a *claim to be checked*, not a result: it follows
from the 24.04 capability measurements, and 26.04 may differ. The first 26.04 run's job is
to report which of those assumptions carried over - most likely candidates for change are the
window-management verbs (`wmctrl` is replaced by `cosmic-tool` on COSMIC) and the settings
app's accessibility tree.

## Tests that exist to make the others trustworthy

These do not correspond to a checklist item, and are the reason a green run means
what it says:

| Test | Item id | Why it is there |
|---|---|---|
| `test_screenshot_permission` | - | A run that cannot screenshot cannot verify anything; it fails first and loudly instead of letting every later GUI read quietly degrade |
| `test_check_brightness` | `brightness.get` | Sanity read of the backlight interface the brightness checklist items depend on |
| `test_get_perf_profile_returns_valid_profile` | `cli.power_profiles_can_be_queried_and_set` (shared with the CLI profile item) | Asserts a queried profile is always one of the three names, so a parse error cannot look like a pass |

## What the bundle holds for each item

For every item id above, `items/<item-id>/<phase>/` holds the command records
(exact argv, return code, stdout, stderr, duration, attempt number), every
screenshot that was shown to the vision model, the prompt text, the raw reply,
the model's element detection, and the active-element crop. `manifest.json` lists
each item with its status and the paths of that evidence; `test_report.txt` is the
human-readable version written at the end. `resume/pytest-output.log` is the
run's full output across every boot. See
[Testing Guide](testing.md#view-artifacts).

## New target: the COSMIC Settings regression checklist

<https://github.com/pop-os/cosmic-settings/blob/master/TESTING.md> - 36 checkboxes in 14
subsections.  The item-by-item map, with the witness for each and the verdicts (28 automatable on
this box, 3 partial, 3 blocked on a device, 1 needing a detached runner, 1 needing one measurement),
is in [COSMIC Settings checklist](cosmic-settings-checklist.md).

Two things this target needs that the system76-power work did not: there is **no accessibility tree
on COSMIC** (no AT-SPI name on the session bus, `at-spi-dbus-bus.service` inactive), so the loop is
screenshot + OCR/detection + `dotool`; and clicks must be converted **per output**, because
`mouseto` normalises to the focused display while a screenshot is the whole layout.  Those primitives
are in the framework now (`harness/display/randr.py`, `harness/gui/{ocr,marks,framediff}.py`,
`harness/cosmic/{state,rows,capability}.py`), driven by `workflows/cosmic_settings/settings.py`.

### Items with a test, and the half each one actually witnesses

Collection count for `./pytest.sh cosmic-settings`: **33 tests in 11 files**, measured on 10.17.90.120 on
2026-12-25 (it grew from the **17 tests in 6 files** last measured by `--collect-only` on 2026-12-22: the three
Sound modules - volume, amplification, balance - and the Panel-slider file came after it), covering **7 of the
36 ids** plus the added regression probes.  Whole-suite runs of the old collection: `20261223T174628Z-3476fa`
on 24.04 - **1 failed, 15 passed, 1 skipped** - and `20261223T180402Z-196d4a` on 26.04 - **1 failed, 13 passed,
3 skipped**; the single failure in both was item 32's panel clock.

**The current collection, whole-suite, on 24.04: run `20261225T215842Z-a86baa` at digest `6ae5029a` - 31
passed, 2 skipped, 0 failed, `not_run: 0`, `Run status: passed`.**  Item 32's panel clock, red in both earlier
whole-suite runs, is green on this box now: all five `test_time_format` items passed, including
`test_seconds_appear_in_the_top_panel`.  The two skips are item 7's two mode halves, and the run states why:
clicking `Dark` on the Appearance sub-page wrote nothing - `witnesses moved 0, config keys 0 and
com.system76.CosmicTheme.Mode/v1/is_dark is still unset` - so the test refused to assert on a state it could not
establish.  That gap was closed the same day: the box's release default is dark with no key stored, so the fixture's
establishment click was hitting the already-selected mode; with the fixture fixed, both items passed (run `20261225T232624Z-11b058`), so the 24.04 collection is 33/33 run and green.  The two `test_display_rearrange` items ran and passed for the first time, which a
single-panel box cannot do at all: the 24.04 machine now has a second enabled output (see the 2026-12-25 run
record for what that cost in geometry bugs, and for the arrangement this run was taken on).
**26.04 has now run the same 33-item collection** (it was previously mapped against the 17-test one).  First pass,
digest `376fef5a`, bundle `20261226T015320Z-3112d8`: **27 passed, 3 failed, 3 skipped, `not_run: 0`**.  The three
skips are what a deliberately single-output box predicts (both `test_display_rearrange` halves - that coverage
stays on 24.04, where it passes - and `test_re_committing_the_stored_name_changes_nothing`, which needs the entry
affordance the preceding item could not establish).  All three failures were then traced to this harness and
fixed: two time-format items decided by an unreadable panel strip, and the amplification item asserting on a
stored key instead of effective state.  Re-running exactly those items, bundle `20261226T052609Z-3978a9`:
**4 passed, 0 failed, 0 skipped**, with the panel evidence in the bundle - `Workspaces Applications Dec 25,
10:30PM` before the toggle and `Dec 25, 22:30` after it, so the 24-hour claim is witnessed on 26.04 as well.

**Which output the settings window opens on is a precondition of this suite, not a cosmetic detail.**  On 24.04
the same 33 items, same box, same arrangement: window on eDP-1 (scale 2) - 31 passed / 2 skipped / 0 failed
(`20261225T215842Z-a86baa`) and again 5 passed / 0 skipped on the modules that had been red (`20261226T061954Z-cd9854`);
window on HDMI-A-1 (scale 1) - 25 passed / 6 skipped (`20261226T015444Z-ad7887`).  Nothing else differed.  So the
workflow records the window's box and output in every run (`placement` in `cosmic_settings.session`'s `window`
detection: which output it wanted, which it landed on, how many launches, whether COSMIC restored the same box,
whether a chord moved it) and the session summary warns when the window is not on the output whose text is drawn
largest.  Two levers were measured and one disproved: **re-launching cannot move the window** (three launches, the
same box to the pixel, `20261226T053021Z-9d8523`) because COSMIC restores the placement of an app it has opened
before; **a drag cannot cross outputs** here, because `drag()` needs both endpoints on one reachable output; the
compositor's own `(Super, Shift, Alt) + arrows` -> `MoveToOutput(dir)` is the lever that can, and it is wired in,
verified only by the re-measured window box (the shipped file also binds `(Super, Alt) + arrows` to
`SwitchOutput`, which moves focus, not the window - not the verb for this).  What actually returned the six items
in the end was a fresh armed session putting the window back on eDP-1 by itself: placement is session state that
flips, so it is measured every run rather than trusted.

Reading a bundle is easier than it was, and one number changed meaning: **`not_run` is now the truncation signal
only.**  A `-k` run used to report its deselections as un-run work (a clean 4/4 focused run printed `not_run: 29`
and `Run status: unknown`), which is exactly the number that catches a run cut short by a boot that never came
back.  Deselections are recorded apart as `deselected: N` with a line naming them as the caller's filter.  And the
bundle's `Skipped:` section carries each skip's **reason**, which is where the six skips' causes were actually
found (`no point along the 'Device name' row put the caret in an entry: typing never repainted the row (best
15636 px, needs 250)`; `every aim was rejected before input`) instead of in a log hunt.

See `docs/run-record-2026-12-25.md`; older counts in `docs/run-record-2026-12-23.md`.
"Covered" below means the item's own words are asserted; where a checkbox has several claims, the row says
which one is proven and the test records the rest as `not witnessed` in its payload, so the bundle cannot be
read as more than it is.

| item id | test | verdict on 24.04 |
|---|---|---|
| `power.mode_applies_and_shows_in_applet` | `test_power_mode.py` × 3 | **passed** - "takes effect" is asserted on `system76-power profile` (the control writes **no config key**, so the daemon is the only witness); the "reflected by top panel applet" half is recorded as not witnessed, because the panel band OCRs to `Workspaces Applications Dec 22, 11:19AM` with no profile word in it.  Radio-group note in the file: clicking *High performance* repaints the *Balanced* ring, 416 px |
| `appearance.color_mode_applies_per_app_type` | `test_appearance_mode.py` × 2 | **passed** for the mode half: clicking `Light` writes `com.system76.CosmicTheme.Mode/v1/is_dark` (which stores `true`/`false`) and repaints the panel strip; the COSMIC-app and GNOME-app halves are recorded as not witnessed.  The no-op case is asserted too: re-clicking the selected mode writes nothing.  **Skipped on 24.04 on 2026-12-25 morning, then passed the same day** (run `20261225T232624Z-11b058`: 2 passed).  The skip was the fixture's premise, not the desktop: the release default is dark **with no key stored**, so `mode_state` clicking `Dark` to establish a before-state hit the already-selected button - `witnesses moved 0, config keys 0 (hover only)` - while `Light` writes `is_dark=false` and ~97 keys.  The fixture now tries both labels and lets the witness decide which established a mode, and its cleanup removes every key the establishment click created rather than only `is_dark`.  The page's own wording is recorded in the test file: `Mode  ✓Dark  Light`, plus a separate `Automatically switch between light and dark modes` switch the item does not claim. |
| `desktop.panel_autohide_immediate` | `test_panel_autohide.py` × 3 | **all three passed on 24.04 and 26.04** (runs `20261222T225228Z-ee5cc6` and `20261222T225330Z-7391c1`).  The switch writes `com.system76.CosmicPanel.Panel/v1/autohide` between `Never` (off, the default every run starts from) and `OnOverlap`, and `cosmic-panel` keeps one pid throughout.  Both immediacy halves - *enable tiling* (**Super+Y**, `ToggleTiling`) and *disable tiling then maximize* (**Super+M**, `Maximize`; Super+Up is `Focus(Up)`) - are asserted as the panel strip changing about 1.5 s after the click and changing again after the click back, measured on **the output the window is on**: `[1920,0,1920,44]` 22771/22778 px tiled and 3324/3316 px maximized on 24.04, `[2560,0,1707,44]` 18149/18159 and 3507/3507 on 26.04.  The precondition has its own witness - tiling from the box width, the maximize from the strip the press itself moves - so it cannot become a product verdict |
| `desktop.dock_autohide_immediate` | `test_dock_autohide.py` × 3 | **all three passed on both boxes**, same shape on `com.system76.CosmicPanel.Dock/v1/autohide`.  A dock is icons, so the witness is the pixel difference between two screenshots of its own strip, `edge="bottom"`: `[1920,1110,1920,90]` 63355 px (tiled) and 10857 px (maximized) on 24.04, `[2560,977,1707,90]` 58376 px and 11034 px on 26.04.  An earlier row here claimed the switch moved the dock 58372 px on 26.04 and **0 px on 24.04** and called that a release difference; it was not - the 24.04 crop was taken from HDMI-A-1 while the window was tiled on eDP-1, so it measured a dock nothing overlapped |
| `time.twenty_four_hour_everywhere` | `test_time_format.py` × 2 | **passed on a freshly installed box, 2026-12-24** (run `20261224T185125Z-158626`): the panel read `Dec 24, 11:52AM` before the toggle and `Dec 24, 11:52` two seconds after it.  It had **failed** on the pre-reinstall box (runs of 2026-12-22 and 2026-12-23: preview followed, panel stayed 12-hour at 2 s, 20 s and 45 s), and the rebuild changed both the box's accumulated config and the build (`cosmic-panel 1796686839~5e11c96` → `1797539714~52b13c3`), so which of the two mattered is not recoverable.  Lock-screen half still recorded as not witnessed |
| `time.seconds_in_preview_and_panel` | `test_time_format.py` × 4 | **passed on 24.04 on 2026-12-24** (run `20261224T233836Z-…`: 4 passed, and the panel half saw seconds in its first reading 2 s after the click).  The control was in a subsection no earlier run had opened. The Date & time page's row `Date & time applet settings` (its words read in order: `Date` x 806, `&` 840, `time` 854, `applet` 887, `settings` 932, at y 633-634, opening `>` at `[1401, 632]`) opens a pane whose own column reads `Date` (y 290), `Day of week` (y 339) and **`Seconds`** (x 1142, y 387, conf 96.6) - probe run `20261224T210754Z-13d40d`, which changed nothing.  Four tests: the pane names the row; the row writes `com.system76.CosmicAppletTime/v1/show_seconds` (key found by diffing, not guessed - on a fresh install the file does not exist until the row is touched, because COSMIC stores a key only once it differs from its default); with that key true the page's preview shows a seconds field (`December 24, 2026 at 3:18:36PM`); with it true the top panel does (`Dec 24, 4:01:45 PM`), measured at 2 s, 20 s and 45 s and then once more after a pointer nudge, so "the value did not arrive" and "the value arrived and was not drawn" are told apart rather than conflated.  Three things had to be measured before the claim could be recorded, all of them the harness's: the pane **covers** the page's preview, so it is closed (by its own `Close` word) before the preview is read and re-opened afterwards; the panel's clock runs the meridiem into the seconds (`3:18:36PM`), so `\b` at the end of the seconds pattern rejected a clock that was showing them; and each test **establishes** its precondition, because a box left showing seconds cannot show the change and the first panel attempt skipped while its own skip message contained a panel clock with seconds in it |
| `displays.rearrange_by_dragging` | `test_display_rearrange.py` × 2 | **both passed on 24.04 on 2026-12-24** (run `20261224T205133Z-980d3e`; probe `20261224T204714Z-7799a9`).  The witness is the compositor, not pixels: `cosmic-randr list` states each output's `Position:` and `cosmic-randr position` restores it.  The model picked the tile at `[1184, 357]` in one call, the drag released at `[925, 357]`, and `HDMI-A-1 (0,0) / eDP-1 (1920,0)` became `HDMI-A-1 (1920,0) / eDP-1 (0,0)`.  The aim is found the way every unnamed control's is - the page's words bound the **area** (`Drag to rearrange them` above, the label clusters `23.1" HDMI-A-1 external display` / `18.0" laptop display` below, because `eDP-1` is not drawn as text anywhere and the pictures OCR as `je)`/`©` at conf 46/66), the model picks the picture, and the compositor says which output moved.  Ink segmentation was measured and rejected: the band's ink is the arrangement panel, one group at 944..1263.  The second test drags **within** one column and asserts nothing moved, which is what makes the first test's change mean something |
| `system.hostname_changes` | `test_system_hostname.py` × 3 | **all three passed on 24.04 and 26.04, and on 2026-12-23 the affordance was located by the multimodal model.**  The edit affordance is an **icon** - a pencil on the `Device name pop-os` row - which OCR cannot name.  `edit_row` now asks `harness.gui.locate`: OCR finds the row, OpenCV segments the shapes in the band right of the value, each candidate is marked with a colour+shape id, the model picks one (`PICK: orange` at x=3304 on 24.04, `PICK: cyan` at x=3837 on 26.04), and the row band decides whether the pick took the entry - one model call each, runs `20261223T173230Z-daa4a7` and `20261223T173920Z-927855`.  Ink runs (columns differing from the band's own modal background) remain as the fallback tier, and they are what an earlier version relied on: the aim that produced the 2026-12-22 pass was x 3303 on 24.04 - the pencil - but x 3624 on 26.04, which is the row's **value text**, not the icon; that release's pencil is at x 3829-3846.  The text is clickable too, so the item still passed, but the two releases put the affordance in different places, which is what makes a hard-coded offset unusable.  Clicking it and typing repainted 332 px / 383 px of the row band and `hostnamectl --static` went `pop-os` -> `pop-os-gt`; the no-change case writes nothing, and the test restores `pop-os`.  The earlier red here ("the field takes text, the system never applies it") was withdrawn: clicking that row's **label** sends the keystrokes to Settings' search field, which is why the content area turned into search results |

Everything the suite learned about where the controls actually live is in
[the run record](run-record-2026-12-22.md): the sidebar pages are **card lists**, so `24-hour time`,
`Device name` and `Automatically hide panel` are one level deeper (Date & time, About, Panel), and the
first probes failed because they asked the card-list pages for them.

### Checks beyond the published checklist

`TESTING.md` does not ask about every control on a page, and some of the ones it does not ask about are the ones
most likely to break a user.  These are the harness's own items - they carry `added.` ids in the bundle, so a
reviewer can tell them apart from a checklist verdict - and each is witnessed at the strongest level available:

| added item | test | verdict on 24.04 |
|---|---|---|
| `added.panel_size_slider` | `test_panel_sliders.py` × 2 | **both passed, run `20261225T012420Z-50696b`** (305 s, nothing skipped).  Operability is asserted on the store key `com.system76.CosmicPanel.Panel/v1/size`: a 128 px drag took `XS` -> `L` (fill +128 px, frame changed 40 785 px) and the strip's text went 12 px tall at y 16-30 to 17 px at y 18-56, so the claim "the setting reached the panel" is a second witness rather than an inference from the first.  The run ends with `size` back at `XS`.  The second test asserts the disc sits where the value says it sits: `XS` measured at ratio **0.103** against a band of 0.00-0.18, with the track measured as **fill + groove** - an earlier version of this test failed on a ratio computed against the grey groove alone, which at a mid-range value is only the part of the track right of the handle, and that suspected product fault was withdrawn as an artifact of the divisor |
| `added.panel_opacity_slider` | `test_panel_sliders.py` × 1 | **passed, same run**: the store key `com.system76.CosmicPanel.Panel/v1/opacity` moved `'1.0' -> '0.5'` while the row's printed number moved `100 -> 50` (the model read the first, OCR read the second) and the pixels agreed with both - ratio **0.982 -> 0.496**.  The key is absent on an untouched install, which is why the test treats `(unset)` as a reading and not a failure, and why it says out loud when a first interaction has created a file that no click removes.  **Re-run after the track-clustering change** (run `20261225T015831Z-fa9d19`, 3 passed in 306.76 s), which is what keeps that change from being a silent risk to the tests that were already green |
| `added.sound_page_rows`, `added.sound_output_volume`, `added.sound_input_volume`, `added.sound_volumes_independent` | `test_sound_volume.py` × 4 | **3 passed, 1 skipped, run of `~/logs/sound-vol6.log`** (689.56 s).  The witness is the sound server, not a screenshot: independence in both directions - `aimed at 47: its own sink 27% -> 47%, the other source 85% -> 85%` and the input direction with the sink quiet.  The skip is the harness refusing to guess: the Input row read **385** while the source sat at 85% - row words `['&', '385', 'volume', 'put']`, a noise glyph fused onto the printed `85`, not reproducible in the no-press survey of the identical state - and `_plausible_value` now re-reads once and then treats an out-of-scale number as a reading gap: the test skips, an independence direction is dropped with the evidence printed, and if no direction survives the test skips rather than passes on nothing.  The survey (sound-survey3.log) also named the danger zone on this page: the word `volume` appears five times, y 298 and 554 the two rows, y 462 and 670 the two `Allows raising the volume to 150%` captions - volume-word lines carrying numbers of their own |
| `added.sound_amplification_switch`, `added.sound_amplification_ceiling` | `test_sound_amplification.py` × 2 | **both passed, run of `~/logs/sound-amp6.log`** (246.86 s).  The checklist's `Allows raising the volume to 150%` is now witnessed twice at once, which no earlier run of this harness had done at the amplified end: `ceiling with amplification off: row 100, sink 100%; with it on: row 150, sink 150%` - the page's printed number and the sink's highest channel agreeing, one press each at `[1395, 303]`.  The switch's witness is the store key, and the click names its row by anchor: with `below="Output volume"` the click at `[847, 447]` wrote `amplification_sink` and left `amplification_source` untouched - the single-word label had previously hit the lower twin and written the wrong device's key.  Restores cover **both** switches to their default, which cleaned the `amplification_source: true` the earlier run had leaked; the level restore now runs **before** the switch goes off, because a row of 150 aimed against the 0-100 scale undershoots (0, 21, 27 - the WARNING that caught it was true) |

### Not yet automated, and what each one needs

| need | items it holds up |
|---|---|
| a locator for each remaining drag target - **the verb itself is proven** (item 17, 2026-12-24: a model-picked tile aim, `dotool` drag, `cosmic-randr` witness) | 15, 19, 20, 31, and the Sound sliders |
| a row that sits below the fold - **fixed 2026-12-24**: `wheel` was missing from the harness entirely, so pages were only ever read in the part that fit the window | anything whose page is taller than the window, including the Panel page's opacity row |
| a maximize verb (no `wmctrl` on COSMIC) | 12, 14, and the tiling-free half of 11 |
| a paired Bluetooth device near the box | 2, 3, 4 |
| finger/touchpad events | 27, 28 |
| a runner that survives its own network being switched off | 1 |
| a control that opens a **list of choices** rather than a switch: COSMIC draws `>` on those rows, and aiming at the row's word opens the list instead of changing anything | 15 (the panel's auto-hide behaviour), and any other `>` row |
| an X11 client with global shortcuts | 30 |
| a measured lock-screen capture | the second half of 32 |
| an app launcher that can open a named COSMIC app and a named GTK app | the two halves of 7 |

