# Testing Guide

## Running Tests

### Basic Usage

```bash
# Run all tests
./pytest.sh

# Run tests for specific app
./pytest.sh system76-power

# Run specific test file
./pytest.sh system76-power/test_brightness.py

# Run specific test
./pytest.sh system76-power/test_brightness.py::TestBrightness::test_brightness_balanced_max

# Pass pytest options
./pytest.sh -v -k "cli"
./pytest.sh --tb=short
```

### Cleanup Options

```bash
# Clean old artifacts (keep 5 most recent) then run
./pytest.sh --clean

# Just clean artifacts
./pytest.sh --clean-only

# Undo machine state an aborted run left behind (passwordless sudoers rule,
# autologin, resume units, idle/lock policy, run marker) and exit
./pytest.sh --cleanup

# Arm sudo/autologin/linger/recovery and exit, without running anything.  This is
# what a box needs before a run started somewhere sudo cannot prompt (ssh, a
# timer).  It prints what is actually armed, read back from the machine, and
# exits non-zero when arming did not happen.
./pytest.sh --setup-only
```

Two properties of these two commands are worth knowing, because both were
learned from a box that behaved otherwise:

- `--setup-only` does **not** run the GUI preflight. Arming needs no desktop, and a
  machine being armed usually has no user session yet - straight after `--cleanup`,
  or after a crash left it at the greeter. Gating it on the desktop aborted it
  before the privileged half ran, while reporting that the arming was in place:
  two `--setup-only` runs on the COSMIC box of 2026-12-14 each exited 0 and left
  `autologin: 0` and no sudoers rule. A run still refuses to start against a
  desktop it cannot drive.
- `--cleanup` states what is left (grant present or absent, recovery unit, resume
  unit) using checks that need no privilege. Asking the installed helper for its
  `status` cannot work there, because the grant it queries is the thing cleanup has
  just removed - which is how the old version ended up printing only a unit name.

### Environment Control

```bash
# Skip destructive/reboot tests
RUN_DESTRUCTIVE_TESTS=0 ./pytest.sh

# Use different artifacts directory
GUI_TESTING_ARTIFACTS=/tmp/artifacts ./pytest.sh

# Resume a previous run
./pytest.sh --resume-run artifacts/2024-01-01_12-00-00
```

## Test Organization

Tests are organized by application:
```
tests/
├── test_idle_guard.py
└── system76-power/
    ├── test_brightness.py
    ├── test_cli_full.py
    ├── test_gui_profile.py
    └── test_perf_profile.py
```

## Test Markers

Use markers to categorize tests:

```python
import pytest

class TestExample:
    @pytest.mark.cli
    def test_cli_operation(self):
        ...
    
    @pytest.mark.gui
    def test_gui_operation(self):
        ...
    
    @pytest.mark.reboot
    def test_requires_reboot(self):
        ...
    
    @pytest.mark.destructive
    def test_changes_system_state(self):
        ...
    
    @pytest.mark.gnome
    def test_gnome_specific(self):
        ...
    
    @pytest.mark.cosmic
    def test_cosmic_specific(self):
        ...
```

One marker is applied automatically: the program marker, from the test's
directory (`tests/system76-power/...` gets `system76_power`). Everything else -
`cli`, `gui`, `gnome`, `cosmic`, `reboot`, `destructive` - has to be written on
the test, and is used for filtering. Of those, `reboot` is the one with
behaviour: without `RUN_DESTRUCTIVE_TESTS=1` (which `pytest.sh` sets), reboot
tests are skipped.

## Writing Tests

### Basic Test Structure

```python
import pytest
from workflows.myapp import MyAppCLIWorkflow


class TestMyApp:
    def test_something(self, artifacts):
        wf = MyAppCLIWorkflow(artifacts=artifacts)
        result = wf.do_something()
        assert result.success, result.summary
```

### Using Artifacts

The `artifacts` fixture provides `RunArtifacts` instance:

```python
def test_with_artifacts(self, artifacts):
    wf = MyAppWorkflow(artifacts=artifacts)
    
    # Workflow will save artifacts automatically
    result = wf.do_something(item_id="myapp.test.item")
    
    # Or save manually
    artifacts.save_text("myapp.test.item", "custom", "data\n", step="debug")
    artifacts.save_image("myapp.test.item", "screenshot", image_path)
```

### GUI Tests

```python
@pytest.mark.gui
class TestMyAppGUI:
    def test_change_via_gui(self, artifacts):
        from workflows.myapp import MyAppGUIWorkflow
        wf = MyAppGUIWorkflow(artifacts=artifacts)
        result = wf.change_via_gui("value")
        assert result.success
```

### Reboot Tests

```python
@pytest.mark.reboot
@pytest.mark.destructive
def test_persistent_setting(self, artifacts):
    # Setup before reboot
    ...
    # Trigger reboot
    ...
    # After reboot, test continues/resumes
    ...
```

### Skipping Tests

```python
import pytest

def test_requires_feature(self, artifacts):
    if not feature_available():
        pytest.skip("feature not available")
    ...
```

### When Two Signals Disagree

A check that reads the machine two ways — the CLI and the screen — can return
two answers, and the test has to say which answer it trusts and why. The rule
`transition_perf_profile` follows, and the one new dual-signal checks should
follow:

1. **The non-visual signal decides what the product did.** `system76-power
   profile` is the machine's own answer; if it disagrees with the requested
   change, the test fails no matter what the screen appears to show.
2. **A visual read that contradicts a confirming CLI read is re-asked once from
   a clean panel** before it counts as a finding. Panel state and the vision
   model are both harness-side failure sources.
3. Then the disagreement is classified, and each branch is charged to whoever
   caused it:
   - the re-ask agrees with the CLI → pass;
   - both clean visual reads agree with each other and disagree with the CLI →
     a genuine discrepancy, so **fail** and record the conflict;
   - the two visual reads disagree with each other while the CLI is stable →
     the panel could not be read reliably, so the visual leg is **inconclusive**
     and the test is decided on the CLI leg alone. A flaky harness is never a
     product FAIL, and a real regression is never waived: the CLI leg can still
     fail the test by itself.

Every branch records a `verify` artifact with both reads side by side
(`verdict_conflict`), and the detection behind each read already preserves the
screenshots, the prompt and the model's raw reply. A summary that ends in
`verdict=cli-only` means exactly that: the screen was not readable, the machine
was.

One caveat on the second bullet, learned the hard way on 2026-12-11: two clean
visual reads that agree with each other are **not** two independent
measurements. They are the same question asked twice, so if the question is
wrong the agreement is worthless. The run that produced the policy then failed
`cli.profile_reflected.balanced_to_battery` and
`gui.power_profile_transition.balanced_to_battery` with the CLI on `battery`
and two reads saying `balanced` - a textbook "genuine discrepancy". The
screenshots say otherwise:

```text
• Battery Life
  Balanced
  High Performance
```

That is the whole profile section of the Pop!_OS 22.04 system menu. The panel
was on battery, exactly as the CLI said. The prompt asked "which power profile
is currently selected or highlighted? answer with 'performance', 'battery', or
'balanced'" - this menu has nothing highlighted, has no row called 'battery'
(it is 'Battery Life'), and marks its choice with a small bullet on the row's
left edge. The model picked a word that was on the screen and in the answer
list. So before a conflict of that shape is treated as a product finding, open
the preserved `detect/*_active.png` and read the panel yourself; if the labels
or the marker in the picture are not the ones the prompt described, the defect
is the prompt. The Pop 22.04 flavor now asks in the panel's own vocabulary
(`MARKER_SELECTION`) for both the profile and graphics menus, and
`harness/platform/popos/pop22.py` carries that reasoning next to the prompts.

The marker is a dot about 7 px across in a 1920x1200 screenshot, which is small
once a vision model downsamples its input. If reads of these menus stay
unreliable with the corrected prompt, the next step is to crop the menu region
before sending it, so the marker survives - the harness currently hands the
model the whole screen for these checks because a GNOME menu has no window to
crop to.

## Debugging

### View Artifacts

Artifacts are saved in `artifacts/<run-id>/` (run id like
`20261211T174442Z-4e40e2`):

- `manifest.json` - every item, its status, and where its evidence lives
- `test_report.txt` - human-readable summary, written when the run finishes
- `items/<item-id>/<phase>/` - per-test screenshots, command records, LLM prompt
  and reply, and the vision model's element detection
- `resume/` - the reboot/resume state: `pytest-output.log` (the run's full output
  across every boot), `completed.json`, `progress`, `attempts`, `resume.sh`
- `plan.json`, `reboot-marker`, `context.json` - what was collected, the pending
  reboot, and the machine/desktop the run recorded

### Measuring Where Menu Rows Are

`Coords` stores a desktop's menu rows as fractions of the panel, and
`adjust_coords` can only correct an aspect ratio - so a value measured on one
panel is a guess on another. To check a machine's own coordinates rather than
argue about them:

```bash
python3 scripts/measure_menu_rows.py --annotate /tmp/menu.png
```

It resets the power profile over the CLI, opens the menu with the same click path
a run uses, clicks one y at a time, and reads `system76-power profile` back - the
same signal the GUI checks assert on. It prints each row's measured band, and
exits 1 if a coordinate the flavor stores lands outside the band of the row it
names. Run it on a machine that has never been measured (Pop!_OS 26.04, for
instance) before trusting its layout. `--annotate` writes the open menu with
labelled grid lines, which is how a disagreement between the sweep and a screenshot
gets settled.

### Auditing a Finished Run
A report says what the harness concluded. To check that each conclusion has
evidence behind it, run the bundle through `scripts/audit_bundle.py` (read-only):

```bash
python3 scripts/audit_bundle.py artifacts/20261211T213624Z-7c6a51
```

It rebuilds each step from its artifacts - the command sequence, the value
measured before a change and after it, the time gap a reboot leaves, and whether
the GUI steps kept the frames and model answers they were decided on - and exits
1 with a `FLAG:` line for anything whose evidence does not support its verdict.
It looks for the ways a pass can be unearned:

- a transition that never started from the mode it claims to start from;
- a "the level moves" assertion that records only the level afterwards;
- a change step with no command and no input-driven evidence;
- a graphics-mode pair that finished faster than a boot is possible;
- a GUI step decided on a number that only exists in the log, not the bundle;
- a manifest row naming an artifact that is not on disk, or artifacts no row claims;
- a gap of more than half an hour between two artifacts with nothing in the bundle
  saying why - the machine was switched off or frozen mid-run, and every later
  verdict was measured after that (`resume/outage.txt` is what explains it).

Two findings from auditing the first complete 22.04 run, both now closed:

- `brightness.balanced_max` and `brightness.battery_max` asserted the backlight
  *drops* after a profile switch and recorded `brightness=7/19 (37%)` with no
  starting value. A threshold on the level alone is also met by a level that never
  moved, so a silently failed `brightness_up_to_max()` would have passed them. They
  now read the level after setting it to maximum, **fail if it is not near maximum**,
  and record `before=` next to `after=`.
- The six GUI power-profile transitions were verified by a CLI readback
  (`get_perf_profile() == target`) that was printed to the log and never written to
  the bundle: the step directory held one line, `set profile battery`. The verdicts
  were right - the log shows every readback matching its target - but the bundle
  could not show it. The workflow now saves that readback as a `verify` artifact.

Both are `NOTE`s rather than faults when they are structural: a roll-up row such as
`gui.graphics_transitions` carries no frames itself because the twelve GUI halves
keep theirs under the paired `cli.graphics_transition.*.gui` ids.

### Run with More Verbosity

```bash
./pytest.sh -vv --tb=long
```

### Debug Output

Workflows and harness code often print debug info to stdout/stderr which is captured by pytest.

### Interactive Debugging

```bash
# Run with pdb
./pytest.sh --pdb

# Drop into debugger on failure
./pytest.sh --pdb -x
```

## Best Practices

1. **Use workflows** - Don't call handlers directly in tests; use workflows for orchestration
2. **Provide item_id** - Helps with tracking and resume
3. **Check artifacts** - Look at saved screenshots/prompts when debugging
4. **Use appropriate markers** - Helps filter tests
5. **Handle environment differences** - Skip if not applicable to current OS/desktop
6. **Keep tests focused** - One logical test per test function
7. **Use fixtures** - The `artifacts` fixture is automatically provided
8. **Be patient with GUI tests** - Vision-based tests can be slower and less deterministic
9. **Add retries where needed** - Workflows often have built-in retries
10. **Clean up** - Framework handles most cleanup, but be mindful of system state

## Validation Policy: local only, no hosted CI

**This project deliberately uses no hosted CI — no GitHub Actions, no workflow files, no runners — and
`hooks/pre-commit` refuses a `.github/` directory so the policy cannot drift in silently.**  Every static
check of the tree runs entirely locally:

* `hooks/pre-commit` (install once per clone with `./scripts/install_hooks.sh`) — compiles every
  digest-covered `.py` in memory, `bash -n`s every digest-covered `.sh`, resolves every local import
  (fatal), and runs the name/attribute checkers as printed WARNINGs.  It is a pure parse: no venv, no
  network, no execution of the tree.
* the `pytest.sh` preflight — the same gates again at run time, plus the witness-tool requirements, which
  can only be checked on the machine that will run the suite.

Validation on the *lab boxes* is not CI: it is measurement, on real hardware, and the rules for it live in
`docs/run-record-*.md`.  For a run that must start where sudo cannot prompt (ssh, a timer), arm the box with
`./pytest.sh --setup-only` rather than inventing a hosted pipeline — including `GUI_TESTING_SUDO_STDIN=1` on
Pop!_OS 26.04, whose sudo-rs keys its credential to the authenticating process.

## Performance Tips

- GUI tests are slow (screenshot + LLM inference)
- Use CLI tests where possible
- Run specific tests during development
- LLM inference time depends on model and hardware
- Set-of-Mark element detection is relatively fast
