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

## Findings, and what they are worth

1. **The top panel clock does not follow the 24-hour switch.**  `act("24-hour time")` wrote
   `com.system76.CosmicAppletTime/v1/military_time`, and the Settings preview changed in the same
   capture (`December 22, 2026 11:47AM` -> `December 22, 2026 11:47`), but the panel band read
   `Workspaces Applications Dec 22, 12:15PM` at 2 s, 20 s and 45 s after the click.  Checklist item
   32 claims the panel follows.  `test_the_top_panel_clock_follows_the_toggle` fails with those three
   readings in its message and keeps the evidence for each.
2. **The About page's Device name field takes text and does not apply it.**  The row's own band changed
   9208 px while typing `pop-os-gt`, and `hostnamectl --static` answered `pop-os` after Enter, after a
   blur click, and 4 s later.  Not yet attributed: an Apply control may exist that OCR has not located,
   or committing may need an authentication prompt that never appeared.  The bundle keeps the
   before/typed/after frames and the aim so a person can decide.  The hostname was restored to `pop-os`
   in every run - `test_a_typed_device_name_reaches_the_system_and_a_new_shell` restores in `finally`
   and prints a warning if it did not.
3. **Desktop -> Window management has no tiling switch in this release.**  Its words, read in full:
   `Super key action / Floating windows / Window controls / Show active window hint / Focus navigation
   follows cursor / Focus delay / Cursor ...`.  So item 11's precondition ("Enable tiling") cannot be
   established by clicking, and `test_the_panel_repaints_immediately_with_a_window_to_hide_behind`
   skips saying exactly that.  Item 12 (maximize a window) is the cheaper way to the same checkbox and
   needs a maximize verb the harness does not have yet.
4. **A switch on an empty desktop can be correct and change nothing visible.**  Auto-hide wrote
   `com.system76.CosmicPanel.Panel/v1/autohide` (value `OnOverlap`) plus `.../exclusive_zone`, and the
   panel strip moved 0 px - nothing was covering the panel.  The item is split: the state half is
   asserted (`test_the_switch_writes_its_setting`, green), the immediacy half is asserted only with the
   precondition established.
5. **Two of the checklist's controls are not on the page the checklist implies.**  No seconds switch on
   Date & time (words: `Time zone / 24-hour time / First day of week / Date & time applet`), and the
   Date & time, About and Panel controls all live **one level below** the sidebar pages, which are card
   lists.  The first probe batch asked those pages for `24-hour time`, `Hostname`, `Automatically hide
   panel` and found none of them.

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
