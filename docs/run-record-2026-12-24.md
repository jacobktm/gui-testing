# Run record: 2026-12-24 — both COSMIC boxes were reinstalled, and the harness needed one thing it had never had

Scope: `system76@10.17.90.120` (Pop!_OS 24.04) and `system76@10.17.91.235` (Pop!_OS 26.04).
Both were wiped and reinstalled today, so today is the first time this harness has ever run on a
machine it did not modify.  Nothing was run on the workstation; every number below was produced on a
lab box, and every bundle named here is on the box that produced it.

## Why this work happened

A suite is only worth what it says about a machine nobody has tuned.  Every green run so far had
happened on boxes that had accumulated months of my own changes — config keys, portal grants,
packages, a sudoers line — and a checklist verdict on such a box is partly a verdict about my setup.
Reinstalling both COSMIC boxes made the question unavoidable: **does this work on a fresh Pop!_OS,
through this repo's own setup path, with nothing typed by hand?**

## The rebuild, and what a fresh box actually needs

Both boxes went through `scripts/reboot_box.sh` (no tty on ssh, so the password is piped to
`sudo -S` by a throwaway shim that is deleted on exit — never typed into a prompt), then
`git clone` → `bash setup.sh` → `scripts/deploy.sh`, non-interactively.  What that needs, and what
the run record for 2026-12-21 does not mention because those boxes were already prepared:

| need | why it is not automatic |
| --- | --- |
| `git` on a bare box | `setup.sh`'s pip and build steps are useless before the repo is on disk, so the driver clones first and runs `setup.sh` second |
| uinput write access | udev rule `60-uinput.rules` + the `input` group, both of which need a reboot to take effect |
| the screenshot portal grant | see the next section — this was the one that looked like a broken compositor |
| a portal the version of which decides the grant format | 24.04 has `xdg-desktop-portal 1.18.4-1ubuntu2.24.04.3`, 26.04 has `1.21.1+ds-1ubuntu3.2` |

After the rebuild both boxes report the same thing at the preflight: `wait_for_session.sh` reaches
READY, `check_setup.py` says the requirements are met, dotool writes `/dev/uinput`, the witnesses
answer, and a capture produces a 3840×1200 (24.04) / 4267×1440 (26.04) frame with thousands of
distinct colours.

## The failure that was not a compositor: `Portal request didn't succeed: Other`

Every capture on both fresh boxes failed with

```
Error taking screenshot: Portal request didn't succeed: Other
```

which reads like a compositor that draws nothing, and for a morning is what it looked like.  It is a
**permission**: `xdg-desktop-portal-cosmic`'s `screenshot.c` reads a row from its own keyfile store
(`~/.local/share/flatpak/db/screenshot`, table `screenshot`, id = the caller's app id) and when the
row is not `yes` it raises an on-screen Access dialog — which nobody over ssh ever answers, so the
dialog times out and the request is denied.  The only trace of that is in the user journal:
`Failed to show access dialog: Timeout was reached`.

The grant is one DBus method (`org.freedesktop.impl.portal.PermissionStore.SetPermission`, signature
`sbssas`), but the format of the value is **release-dependent**, measured today rather than assumed:

| box | portal core | accepted value | what the other one does |
| --- | --- | --- | --- |
| 24.04 | `1.18.4-1ubuntu2.24.04.3` | `yes` (lowercase) | `YES` → `Wrong permission format, ignoring (YES)`, then the same denial |
| 26.04 | `1.21.1+ds-1ubuntu3.2` | `YES` | — |

1.18.4's `permissions_to_tristate` compares lowercase; 1.21.1 accepts the uppercase form.  The
release where that changed is not pinned from the sources available on these boxes, so
`scripts/grant_screenshot_permission.sh` does not claim to know: it tries one form, **verifies by
taking a screenshot**, and only then tries the other.  Which app id the core resolves
`cosmic-screenshot` to is not readable from the box, and removing any of the three candidates was
measured to break capture again, so all three are written.  `setup.sh` runs this helper, so a setup
that prints success is now a setup where the box can see its own screen.

## A gate that had never passed: `wait_for_session.sh` asked for a flag that does not exist

That script exists because a suite started during session startup skips everything at the capability
gate — run `20261223T204305Z` on 24.04 produced three skips and no measurement — but its own final
check ran `cosmic-screenshot --file "$probe"`, and `cosmic-screenshot` has no `--file`: `--help`
lists `--interactive`, `--modal`, `--notify` and `-s/--save-dir`.  clap exits

```
error: unexpected argument '--file' found
```

so the gate failed on every box it ever ran on, and the workaround for it was invisible.  It now
captures the way the backend itself does — `--save-dir` into a directory made for it, with
`--interactive=false` — and if no frame appears it says which of the four preconditions is missing
(socket, `cosmic-comp`, an enabled output, the portal grant) instead of printing a capture error.
`launch_suite.sh` goes through that gate and derives `WAYLAND_DISPLAY` from the socket rather than
naming it.

## A hole in the deploy proof, found by the thing it was supposed to catch

`code_digest` exists because a box once ran December-11 code while its checkout claimed otherwise.
It globs `*.py`, so **shell under `scripts/` was outside the proof** — and today the first change to
a `.sh` file since then demonstrated the consequence: the rewritten `grant_screenshot_permission.sh`
was deployed, `deploy.sh` printed "code matches", and the box then ran the previous copy of it.
Both sides moved together (`conftest._code_digest` and `scripts/deploy.sh`) so the printed number
means the bundle's number: shell, the session gate, the launch chain and the capture grant now sit
inside the digest.

## The two contested findings, re-measured on a clean install

Both were recorded on 2026-12-23 as possibly self-inflicted — my own config, my own earlier
interactions — and the fresh installs were the only way to settle them.  Run
`20261224T185125Z-158626` on 10.17.90.120, `cosmic-settings 1.12.0~1798041764~24.04~93fdf5e`,
`cosmic-panel 1.12.0~1797539714~24.04~52b13c3`, `cosmic-comp 0.1~1798052684~24.04~2b5c481`:
**4 passed, 2 skipped** in 651.79 s.

| finding | verdict on the fresh install |
| --- | --- |
| the 24-hour toggle changed the Settings preview and never redrew the **top-panel clock** (item 32) | **not reproduced.** the panel band read `Dec 24, 11:52AM` before the toggle and `Dec 24, 11:52` **2 s after it**, on the output the strip is drawn on (`eDP-1 [1920,0,1920,40]`), so the assertion that had failed twice now passed on its first reading |
| the Panel **size** slider's handle was drawn at ratio 0.751 while `size=S` | **not reproduced.** `test_the_panel_size_row_draws_its_handle_where_its_value_is` passed, and `test_the_panel_size_control_can_be_operated` passed with the size key restored afterwards |

That settles the direction of both: neither is a property of a Pop!_OS install, and the earlier
results belonged to the boxes I had been driving for weeks.  What is **not** settled is which of the
two differences caused them, because the rebuild changed more than one thing — the box's accumulated
config *and* the build (`cosmic-settings` went from `1796414287~5a98461` to `1798041764~93fdf5e`,
`cosmic-panel` from `1796686839~5e11c96` to `1797539714~52b13c3`).  The old boxes are gone, so the
question cannot be narrowed retroactively.  What the record keeps is the evidence that a clean box
passes, which is what a checklist verdict is supposed to mean.

The two skips in the same run are gaps, not verdicts, and both now have a next step:

* **item 33, seconds** — skipped with the words it read, which include `> applet Date & time
  settings`: the seconds control is under the **Date & time applet** subsection, a part of the page
  this harness had never opened.  `probes/time_applet_settings.py` goes there and reports what is on
  it, changing nothing.
* **the Panel opacity row** — `no method changed the opacity row's printed value (100 -> unreadable)`,
  i.e. still the drag verb, which is the next section.

## The drag verb, and the display arrangement page

Item 17 of the COSMIC checklist is the one checkbox whose claim *is* a drag:

    - [ ] Plug in a second display. Displays can be rearranged via dragging.

Every item that needed dragging had been skipped with "the drag verb is unproven", which is the kind
of gap that never gets closed by reasoning about it.  It was closed by choosing the one control with
a witness that does not depend on pixels: `cosmic-randr list` states each output's `Position:` and
`cosmic-randr position <output> <x> <y>` sets it.  So the test reads the arrangement, drags, reads it
again, and can put the box back exactly — which is what made it safe to try at all.

**Measured on 10.17.90.120, probe run `20261224T204714Z-7799a9`:** the model picked the tile at
`[1184, 357]` in one call, the drag released at `[925, 357]`, and the compositor went
`HDMI-A-1 (0,0) / eDP-1 (1920,0)` → `HDMI-A-1 (1920,0) / eDP-1 (0,0)`.  The arrangement was then
restored and re-read.  **Item 17 holds on this box, and the drag verb now has a witness** — which
removes the blocker that items 15, 19, 20 and 31 were sitting behind.

Getting the aim right took three measurements, each of which invalidated the previous plan:

| what was tried | what the page actually does |
|---|---|
| aim at the output name (`eDP-1`, `HDMI-A-1`) | only `HDMI-A-1` is drawn as text. `eDP-1` appears nowhere on the page, which reads `23.1" HDMI-A-1 external display` and `18.0" laptop display` — so a name-keyed aim can only ever find half the tiles |
| segment the two pictures by ink | the ink in that band is the arrangement **panel**: a filled rounded rectangle, so every column inside read as occupied (coarse profile `0,0,0,0,0,0,0,90,88,89,90,90,90,90,100,100,100,100,96,100,0,0,0,0,0`) and the tiles merged into one group at 944..1263 |
| bound the area by the page's own words, and let the model pick the picture | this works. The instruction `Drag to rearrange them` (y 264–278) bounds it above, the label row (y 478) bounds it below, and the label clusters give the two columns — x 839–1051 centred at 945, x 1210–1337 centred at 1273. The model's mark inside that band is the aim; **the compositor says which output moved**, so no output name has to be readable at all |

The pictures are not text: OCR reads them as `je)` at conf 46.0 and `©` at conf 66.2, while every word
of the labels reads at 91.1 or better — which is what lets the label row be chosen by confidence
rather than by naming anything.  That separation is now `harness/cosmic/displays.py`, used by both
`probes/display_rearrange_drag.py` and the checklist test
`tests/cosmic-settings/test_display_rearrange.py`, whose second test drags a tile **within** its own
column and asserts the arrangement does *not* change — the control that stops "the arrangement moved"
from meaning "the arrangement moves by itself".

## A framework bug the drag found on the way

`locate()` raised on its first use with a real capture:

```
TypeError: argument should be a str or an os.PathLike object where __fspath__ returns a str, not 'Screenshot'
```

A capture in this package **is** a `Screenshot` — that is what `_shoot` and the capture backends
return — so a caller handing on what it was given reached `Path(...)` inside artifact archiving, in a
function whose docstring says "Never raises".  Two defects, both fixed: `locate` now takes the path at
its boundary (it also used `str(frame_path)`, which would have quietly sent a dataclass repr to the
model instead of an image), and `preserve_capture` accepts either form while still reporting anything
it cannot archive.  `ask_about_sheet` now catches archiving failures instead of propagating them,
because losing an artifact must never become a product verdict.  The earlier reason this never
surfaced is instructive: the workflow's own `locate` calls pass `""` for the frame path, so the type
error was unreachable from the suite and only a new caller walked into it.

## Three capability gaps the page work exposed, all of them the harness's

### A display arrangement can be left wrong, and nothing in the suite noticed

After `tests/cosmic-settings/test_display_rearrange.py` passed both of its tests, the box was found
holding `HDMI-A-1 (0,0) / eDP-1 (0,1080)` — a **vertical** stack, neither of the two horizontal layouts
those tests move between.  The next capture read `1920x2280` instead of `3840x1200`, and the applet probe
that ran next produced frames that OCR read as `.`, `/` and `~` at conf 41–81 with `0 px changed`.  That
is why its two runs at 21:03 and 21:04 look inexplicable: every coordinate in a GUI test is meaningless
once the layout is not the one the box is supposed to have.

The cause was not established, and `set_positions` is now written so the next occurrence answers it
itself: it used to fire every `cosmic-randr position` call, **discard the return code and stderr**, and
re-read once immediately.  It now records each call's exit status and stderr, waits, and re-reads twice,
so a rejected call and an effect that lands late are told apart.  Related: the test's own restore check is
deliberately a warning rather than an assertion — correct, since a failed cleanup is not a product fault —
which is exactly why a failed restore passed unnoticed.  It prints the same evidence now.

### The harness had no wheel

No scroll verb existed anywhere, so every page taller than its window had only ever been read in the part
that happened to fit.  The measured symptom is the Panel page on this box: at the top, its words end
`... Gap screen Extend panel edges to` — a row cut in half by the bottom edge of the window — and the
opacity row was reported as "no word matching '100' was read".  `dotool --help` on the installed 1.6 lists
`wheel AMOUNT` and `hwheel AMOUNT`, so `harness/dotool` gained `wheel`, and the workflow gained
`scroll` (pointer placed through the same output conversion a click uses, same refusal rule) and
`reveal_word` (scroll until a word is readable, recording the last words at each step).

Whether a control is **below the fold** or **not on the page at all** changes a verdict, and before this
there was no way to ask the question.

### `pytest.sh` could die without saying anything

`pytest.sh --setup-only` over ssh printed **nothing at all** and exited 1.  `bash -x` showed where: the
preflight line

```bash
python3 scripts/check_setup.py --suite system76-power --suite cosmic-settings --json > "$REQ_LOG" 2>&1
```

runs under `set -euo pipefail`, and `check_setup.py` exits 1 whenever anything required is absent.  So the
script stopped at the line whose whole purpose is to *report* what is absent — and it stopped in exactly the
case the "not fatal" warning branch below it was written for, an ssh session with no `WAYLAND_DISPLAY`
(`missing = [{"name": "session environment", ... "no WAYLAND_DISPLAY or DISPLAY in the environment"}]`).
The JSON is now read and the status ignored, so the report it was written to produce is produced.

This was not a lab accident: the same hole blocks the system76-power suite on a fresh box, because the
privileged helper and its sudoers rule are installed further down the same script, past the line that died.

### A `NameError` on a path no test takes

Two of them reached a lab box on 2026-12-24, both invisible to `py_compile`:

* `tests/cosmic-settings/test_time_format.py` called `run_witness(...)` on the failure path of two tests
  that **pass** on this box.  Anyone trying to reproduce the panel finding on a box where it does reproduce
  would have got a stack trace instead of the finding.
* `workflows/cosmic_settings/settings.py` called `wheel(...)` from the scroll verb added that same day.

`scripts/check_names.py` now asks the one question that catches this class — *which global names does this
file read without ever binding?* — using `symtable` rather than a hand-rolled `ast` walk, so parameters,
comprehension scopes, `with`/`for`/`except` targets and a closure's free variables are not mistaken for
missing imports.  It runs in `pytest.sh`'s preflight and is deliberately not fatal: a name installed at
runtime is legal Python, and a preflight must never be able to stop a measurement run on a false positive.

**The pattern worth keeping is the first one.**  A green test's failure path is code that runs once a year,
on the day it matters most, and this harness had never exercised any of it.

## Item 33's control was one level deeper than the search

The seconds toggle is not on the Date & time page.  It is inside **Date & time applet**, and the row's own
words, read on 2026-12-24 (probe run `20261224T210754Z-13d40d`):

| on the Date & time page | on the Date & time applet page |
|---|---|
| the row reads `Date`(x 806) `&`(840) `time`(854) `applet`(887) `settings`(932) at y 633–634, with COSMIC's opening `>` at `[1401, 632]` | its own column reads `Date` (x 1142, y 290), `Day of week` (y 339) and **`Seconds`** (x 1142, y 387, conf 96.6) |

`open_subpage("Date & time applet")` opened it — `26 552 px, 3 new words`.  Two things about that sentence
are worth keeping, because both looked like blockers at the time:

* the row's words come out **in label order**, so `find_phrase`'s rule (every token of the label to the
  right on one line, a line may carry more words than the label) already matches it.  A change to the
  matcher to accept out-of-order words was written, deployed, and reverted: it was justified by the two
  runs above, whose frames were unreadable for the layout reason, not because the row was strange.
* what did fail once was the click, not the match: `open_subpage("Date & time")` reported
  `'Date & time': 0 px, 0 new words` at 21:03 on a row it had just aimed at, while a minute earlier the
  same call read `17 033 px, 25 new words`.  A first click that changes nothing is real, so
  `open_subpage` now re-reads and re-aims once, which also means a row that moved is aimed at where it is.

A third thing the first version of these tests got wrong, and it was the test's fault and not the product's:
**the pane covers the Date & time page's preview.**  With the pane open the content words hold no clock text
at all, while the same page without the pane reads `December 24, 2026 at 2:02PM`.  An assertion about the
preview made with the pane open therefore cannot pass, which is what the first preview test did.  It closes
the pane now - by the `Close` word the pane itself draws, with Escape as a fallback and the clock line
coming back as the witness that it worked.

The key the row writes was found by diffing rather than guessed:
`com.system76.CosmicAppletTime/v1/show_seconds`.  It does not exist on a freshly installed box, because
COSMIC stores a key only once it differs from its default, so "absent" is read as the default and that
reading is stated in the code rather than assumed: the fresh box showed a panel clock with no seconds field
and no such file.

Item 33 therefore went from "skipped, gap" to four tests: the pane names a `Seconds` row; that row writes
`show_seconds`; with the key true the Date & time page's preview shows a seconds field; with it true the top
panel does, measured at 2 s, 20 s and 45 s and then once more after a pointer nudge, so "the value did not
arrive" and "the value arrived and was not drawn" are told apart rather than conflated.

## Also fixed while working on this page

`go_to_page` takes the **page key**, and looks up the sidebar word (`SIDEBAR_LABELS["displays"]` →
`Displays`) and the stored page id (`PAGE_IDS["displays"]` → `display`) itself.  Passing the sidebar
word navigates correctly and then fails its own witness.  Measured: `go_to_page("Displays")` clicked
the real row, changed 92 217 px and made `active_page` read `display`, and reported
"not reachable" because the expected id was the literal `'Displays'`.  `probes/stale_repaint_sweep.py`
did exactly that in its page list, so **the Displays page had never been swept** for the stale-repaint
bug, and its run record's "0 stale controls" silently excluded item 17's page.  Both are corrected, and
the sweep's list is now keys only.

`wait_for_session.sh` printed `outputs:` with nothing after it because `cosmic-randr` paints an SGR
escape before each name (`^[[1mHDMI-A-1^[[0m (enabled)`) and the gate grepped for a name at the start
of the line — a healthy two-output session reporting none.
