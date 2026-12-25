# Reboot Handling

The framework supports tests that require rebooting the system (e.g., graphics mode changes). This is handled through autologin configuration, resume mechanisms, and state persistence.

## Overview

Reboot tests:
1. Run setup before reboot (autologin, resume unit)
2. Execute test that triggers reboot
3. After reboot, autologin logs in
4. Resume unit continues pytest from where it left off
5. Cleanup restores original state

## Components

### harness/reboot/

- `autostart.py` - Autostart/resume unit management
- `session.py` - Session handling
- `system.py` - System reboot operations
- `resume.py` - Resume logic
- `helper.py` - Privileged primitives behind the root-owned sudo wrapper
- `idle.py` - Idle blanking / screen-lock disable and restore
- `recovery.py` - Run marker + boot-time self-healing recovery unit
- `__main__.py` - CLI for reboot management

### conftest.py

Handles reboot test coordination:
- Detects reboot tests during collection
- Prepares autologin/resume before tests
- Tracks completed tests across reboots
- Disables idle blanking/locking for the run (re-applied on resumed runs)
- Restores state after completion

### pytest.sh

Sets up passwordless sudo for reboot operations, manages autologin, and disables
idle/screen locking before pytest starts.

## Idle and Screen Locking

A long GUI run would otherwise blank the display or lock the screen, which
breaks screenshot capture and click coordinates. `harness/reboot/idle.py`
disables this per desktop, using only the backend for the detected desktop:

| Desktop | Mechanism |
| --- | --- |
| GNOME (Pop!_OS 22.04, Ubuntu) | `gsettings` keys for idle delay, screen locking, idle dimming and idle suspend. Key existence is probed with `gsettings list-keys`, so an **unreachable session bus is reported as an error** instead of looking like "every key is undefined". Keys the installed GNOME genuinely does not define are skipped. Applied keys are read back and logged; the critical subset (`idle-delay`, `lock-enabled`) is verified. A `gnome-session-inhibit` process also inhibits idle for the run. |
| COSMIC (Pop!_OS 24.04+) | `cosmic-idle` config: `~/.config/cosmic/com.system76.CosmicIdle/v1/{screen_off_time,suspend_on_battery_time,suspend_on_ac_time}` set to `None` (RON) to disable the timeout, then read back. |

`disable_idle()` returns a structured report — `{backend, applied, values,
readback_ok, errors}` — and `pytest.sh`, `conftest.py` and the resume script
all print its errors plus a loud warning when protection is not active.
`tests/test_idle_guard.py` (sorted to run first by conftest) then asserts the
protection is live — `idle-delay == 0`, `lock-enabled == false` on GNOME, all
timer files `None` on COSMIC — so a run that would wander into a locked
session fails in seconds instead of ~20 minutes later inside a capture.

Original values are saved durably to `~/.local/share/gui-testing/idle_state.json`
before the first change. Saving is idempotent, so a resumed run after a reboot
re-applies the disable without overwriting the originals. The generated resume
script re-applies the protection **before pytest starts** (right after the
session socket wait), covering the gap between autologin and
`pytest_configure`. Cleanup restores the saved values, and COSMIC files that
did not exist before are deleted.

Run it manually with:

```bash
python3 -c "from harness.reboot import save_idle_state, disable_idle; save_idle_state(); print(disable_idle())"
python3 -c "from harness.reboot import restore_idle; restore_idle()"
```

## How It Works

### 1. Test Collection

In `conftest.py`:
```python
# Remember which reboot tests will actually execute
config._gui_reboot_items = [
    item.nodeid
    for item in items
    if item.get_closest_marker("reboot") and not item.get_closest_marker("skip")
]
```

### 2. Setup (Before Tests)

`pytest.sh` performs the privileged setup (it asks for your sudo password once),
then `conftest.py` installs the resume unit:

- Install the root-owned privileged helper at
  `/usr/local/libexec/gui-testing-privileged`, together with a root-owned copy
  of `harness/` at `/usr/local/libexec/gui-testing`. The sudoers rule grants
  exactly three fixed commands — the helper, `/usr/bin/systemctl reboot`, and
  `/usr/bin/systemctl restart com.system76.PowerDaemon.service` — with no
  wildcards, and it is validated with `visudo -cf` *before* being installed.
  Granting `python3 -m harness.reboot` directly would be a root escalation, and
  granting `tee`/`cat`/`rm` would be arbitrary root file writes; see
  `harness/reboot/helper.py`.
- Enable autologin via the helper: `sudo -n /usr/local/libexec/gui-testing-privileged enable`
- Install resume systemd user unit
- Save run directory and pytest args for resume
- Install + enable the boot-time recovery unit (`gui-testing-recover.service`,
  see below). It re-arms on every `./pytest.sh` run.

### 3. Test Execution

Tests marked with `@pytest.mark.reboot` run normally. When a reboot is triggered, the system reboots.

### 4. Resume After Reboot

After reboot and autologin:
- Resume unit starts pytest with `--resume-run <run_dir>` and `GUI_TESTING_RESUMED=1`
- `conftest.py` loads the previous run
- Tests completed before reboot are skipped (outcome overridden)
- Remaining tests execute
- Boot budget: each collected reboot test costs exactly one boot, so the cap is
  derived at collection time — `attempt_budget(reboot_tests)` = reboot tests + 8,
  clamped to 12..80 (a 13-item Pop!_OS 22.04 switchable run gets 21, not 12).
  The real loop guard is forward progress: `<run_dir>/resume/completed.json` is
  counted before every attempt, and `NO_PROGRESS_LIMIT` (3) consecutive boots
  that complete nothing new end the run.
- On give-up the unit disables itself, writes a readable
  `<run_dir>/resume/GAVE_UP.txt` (reason, boot count, verdicts so far, which
  items were still in `"phase": "rebooting"`), keeps the `GAVE_UP` marker,
  regenerates the report with `python -m harness.report <run-dir> "<reason>"`
  and restores the idle/lock settings it changed.
- `conftest.py` refreshes the run marker (`~/.local/share/gui-testing/run-active`)
  on every boot, which keeps boot-time recovery from cleaning up a live run.

### 5. Cleanup

After all tests complete:
- Restore autologin settings and remove the resume unit (`finish_reboot`,
  which keeps the sudoers grant alive because the final reboot still needs it)
- Drop the run marker, restore graphics mode/brightness, then trigger the
  final reboot; the passwordless sudoers rule is removed after the last
  reboot attempt — or by the boot-time recovery unit on the next boot if the
  reboot kills pytest first.

## Boot-Time Self-Healing

A reboot kills the pytest process that set everything up, and a crash or
Ctrl-C can leave autologin enabled, a passwordless sudo rule, and a resume
unit behind. On a throwaway test install that leaked state can make the
machine unbootable-into-a-usable-desktop, which is exactly what forces a
reinstall. The harness therefore converges the machine back to a clean state
at boot instead of trusting the test process to clean up:

- `harness/reboot/recovery.py` writes a per-user **run marker**
  (`~/.local/share/gui-testing/run-active`) at collection time and refreshes
  it on every boot of a multi-boot run. The marker records the **kernel boot
  id**, which is what makes "is the run still alive" answerable: only a process
  running on *this* boot can stamp this boot's id.
- `pytest.sh` installs a root-owned script at
  `/usr/local/libexec/gui-testing-recover` plus a `gui-testing-recover.service`
  unit that runs at every boot. It reads every marker:
  - a marker carrying the current boot id → the run is live, change nothing;
  - a marker older than `DEFAULT_MAX_RUN_AGE_MIN` (90 min) → the run is gone;
  - otherwise (marker from an earlier boot, still recent) the run may simply
    not have resumed yet, so the script schedules **one** recheck with
    `systemd-run --on-active=360s` and leaves things alone. If nothing stamped
    this boot by then, the run is gone.
  When the run is gone it revokes `/etc/sudoers.d/gui-testing`, calls the
  privileged helper's `recover` action (restore display-manager config, delete
  resume units, disarm the safety net below), deletes leftovers by hand if the
  helper is missing, and disables itself.

  Before this, the only rule was "marker younger than 12 hours", so a machine
  that hard-froze mid-run kept passwordless sudo and autologon enabled until
  someone came back — which after a freeze may be hours later.
- The unit stays enabled after a clean boot so the *next* boot re-verifies
  the machine is clean; each `./pytest.sh` run re-arms it.

## Run-Scoped Safety Net

Two things are armed by `pytest.sh` for the duration of a run and put back by
its cleanup, by `--cleanup`, or by the boot-time recovery unit if the run died
without cleaning up. Both are recorded under `/var/lib/gui-testing/` so the
machine gets back exactly what it had before.

- **Kernel guard** (`kernel.panic=30`, `kernel.panic_on_oops=1`,
  `kernel.softlockup_panic=1`, `kernel.hardlockup_panic=1`, and
  `kernel.nmi_watchdog=1` where the CPU allows it). A GPU driver Oops does not
  just fail a test: with interrupts disabled the machine stops responding, so
  resume never runs and the run waits for a power button. Panicking turns it into
  a reboot the resume unit picks up in seconds. `softlockup_panic` only catches a
  loop that still takes the scheduler tick; a CPU stuck with interrupts off needs
  the NMI-based hard lockup detector, and that detector is off unless both
  `hardlockup_panic` and `nmi_watchdog` are set - measured on the Pop!_OS
  24.04/COSMIC box, which showed `hardlockup_panic=0` and `nmi_watchdog=0` after
  sitting 3984 minutes dead after a reboot it asked for, with nothing in
  `/sys/fs/pstore` to say why. `kernel-guard status` prints which of these are
  live, and the arming report says so when the NMI watchdog cannot be enabled.
  The saved pre-run values are kept in `/var/lib/gui-testing`, which survives a
  reboot while the sysctls themselves do not, so `kernel-guard on` re-reads the
  machine and re-applies whatever fell back instead of trusting the state file:
  a stale file used to make arming report success on a machine whose guard had been
  off since the last boot.
- **Linger** for the desktop user. logind stops `user@<uid>.service` when the
  user's last session ends, and a resumed run is a unit inside that manager —
  so stopping the display server (which a discrete-GPU power toggle needs)
  would otherwise end the run with it. Linger is read with
  `loginctl show-user <user> -p Linger`, falling back to logind's own marker in
  `/var/lib/systemd/linger/`, because `loginctl show-linger` is a newer verb:
  Pop!_OS 22.04 (systemd 249) answers "Unknown command verb", and a probe that
  trusted it reported linger off on a machine where the run had just armed it.

```bash
# Undo an aborted run's leftovers without running anything:
./pytest.sh --cleanup          # sudoers rule, autologin, resume units,
                               # idle/lock policy, run marker, safety net
```

## After a Run: the Box Is Not GUI-Testable

The cleanup above is correct for a machine that should go back to being an
ordinary desktop — and that is exactly why a finished run leaves a **lab** box
unable to run GUI tests (measured 2026-12-25, at the end of the system76-power
CLI suite on the 26.04 box):

* autologin is restored (disabled) and the sudoers rule is gone, so the next
  boot lands at a greeter nobody can type a password into;
* `restore_idle()` puts COSMIC's screen-off and idle-**suspend** timers back,
  so an idle session suspends — and a suspended lab box cannot even be
  ssh'd into. The window between the run's cleanup and that suspend is the
  only window there is to re-arm.

`scripts/arm_gui_session.sh` (run on the box, sudo passphrase on stdin) puts
the box into a test-ready **resting state** instead: it re-arms through
`./pytest.sh --setup-only` (which also sets keep-setup ON, so the reboot below
does not tear that down again), sets the three `CosmicIdle` keys to `None`
*without* saving originals — so the next run's first-wins idle save captures
`None` and its own teardown restores `None`, and the test-ready state feeds
itself — and reboots, because cosmic-idle reads its config at session start,
which makes the clean session *be* the boot. `scripts/watch_and_arm_gui.sh` is
the box-side half of the race: it waits for the run marker
(`~/.local/share/gui-testing/run-active`) to vanish and arms immediately,
watching the marker rather than `pgrep`, because a `pgrep` of "pytest" matches
the watcher's own command line and waits forever.

## Which reboot a test asks for

`harness.reboot.system.reboot()` walks a ladder and stops as soon as the boot ID
changes.  The order matters and was set by measurement, not preference
(2026-12-11/14, Pop!_OS 24.04/COSMIC, 30 boots in one run):

| how the boot ended | boots | came back |
| --- | --- | --- |
| reached systemd's shutdown sequence (initrd `systemd-shutdown` in the journal, one wtmp `system down` record each) | 12 | all within 30 s |
| stopped at the sudo line for the helper's raw `reboot(2)` verb, no further journal record | 18 | **four never came back**: 9.1, 20.2, 103 and 3984 minutes of a black panel until someone forced the power off |

So the ladder opens with an **orderly** request - the helper's `reboot-graceful`
verb, then polkit `systemctl reboot` - and the abrupt `reboot(2)` family is the
fallback it falls to.  An orderly request lets systemd stop the display manager and
the power daemon, so the kernel's device shutdown is not run underneath a compositor
still holding the GPU the test just switched.  `GUI_TESTING_REBOOT_METHOD=raw`
restores the old abrupt-first order for re-validating a machine that passed with it
(the 53/53 Pop!_OS 22.04 run of 2026-12-11 used it).

**A shutdown that systemd has already taken over is never issued another reboot.**
Each request gets the confirmation window its kind deserves: a few seconds for an
abrupt one, `ORDERLY_CONFIRM_SECS` for an orderly request, because systemd works
through its units for a minute or more and the old boot ID is normal during that.
Once `/run/systemd/shutdown/scheduled` exists, the harness waits
(`SHUTDOWN_WAIT_SECS`) instead of escalating.  It used to wait five seconds, see the
boot ID unchanged - which was simply an orderly shutdown in progress - and then fire
`reboot(2)` on top of it.  The stalled boots have exactly that shape: an abrupt
syscall running the kernel's device shutdown while the orderly sequence the test had
asked for was half-done.  If a scheduled shutdown still has not restarted the
machine after its window, the only lever that cannot collide with it is SysRq `b`,
which skips the device-shutdown stage outright, and the failure is reported as what
it is: *a reboot was requested and the machine did not restart*.

Whatever kind of reboot is asked for, the helper arms the stall detectors a moment
before asking (`arm_reboot_stall_detectors`): `kernel.hung_task_panic=1`, a
`kernel.hung_task_timeout_secs` of 120 if the box had it disabled, a
`kernel.printk` that reaches a `loglevel=0` panel, and `kernel.panic=30` **only**
where the machine's own value is the distro default of 0 - an operator's `-1` (keep
it up for a debugger) is left alone.  These are written at reboot time rather than
armed for the duration of a run, so there is nothing to put back: the box is going
down either way.  Without them a stall in the shutdown path is both invisible and
permanent, which is what turned four reboot requests into a four-day outage; with
them it becomes a panic that `efi_pstore` records and `kernel.panic` restarts.

Every one of those verbs also logs what it did to the journal
(`logger -t gui-testing-reboot`), because a successful reboot verb cannot report
anything to its caller - the kernel kills the process on the way down - and the
journal of the boot that asked is then the only account of whether the kernel ever
began restarting.

Evidence the run files away:

- `resume/outage.txt` - how long the machine was silent between boots (written when
  it is 15 minutes or more).
- `resume/previous-boot.txt` - the boot that ended, read through the helper's fixed
  `boot-log` views (`--list-boots`, the previous boot's last 120 records, its last
  60 kernel records, and both pstore locations).  Journal reads need root on these
  boxes, which is why the views are a closed set of command lines rather than
  arguments.
- `ABORTED-no-live-run.txt` - the same journal tail, written by the recovery unit,
  which runs as root and so can read it directly.

`tests/test_reboot_ladder.py` pins all of this: the ladder's order, the
classification of each command, the never-stack rule (simulated - recorded commands,
fake boot ID, fake `/run/systemd/shutdown/scheduled`), the stall-detector writes
against a temporary `/proc/sys`, and that `boot-log` never lets caller text reach a
command line.

## Discrete GPU Power Toggles

`test_graphics_power_query_set` unbinds the dGPU (`system76-power graphics
power off`), and doing that while a process still has the device open is not a
soft failure: on nvidia-open 595 / Pop!_OS 22.04 the driver unload NULL-derefs
in `nvidia_modeset`, the kernel oopses, and Xorg exits with irqs disabled.
The test is sorted last, so this looked like "the machine freezes after about
twenty graphics transitions" when it was one test doing it every time.

The workflow therefore:

1. reads the discrete GPU's device nodes from sysfs and lists processes holding
   them (`handlers/system76_power.system76_power.device_holders`);
2. if anything holds it, checks that stopping the display manager cannot kill
   the run — linger is on for the user, **and** this pytest process is not
   itself inside the graphical session it is about to end (its cgroup's
   `session-<n>.scope` is resolved to a logind session, and a session of type
   `x11`/`wayland` means the display manager owns the process; a run over SSH
   or one started by the resume unit is fine);
3. stops the display manager through the privileged helper
   (`$PRIV_BIN dm stop`) and waits for the holders to go;
4. **skips** the test — with the holding processes and the reason preserved as a
   `detect` artifact under the item's `skip` phase — if the display server
   cannot be stopped, linger is off, the run would be killed by stopping it, or
   the holders do not go away. It never attempts the toggle unsafely;
5. restarts the display manager once the dGPU is powered back on, then waits for
   a **user session**, not merely a running unit: a stopped display manager can
   come back as a login screen, which counts as "running" while leaving every
   later GUI test clicking at a greeter. The outcome (`dm start`, session up or
   not, for which user) is recorded as an artifact.

A hung `system76-power` client is handled by killing its own process group (the

### Stopping the display manager must not stop the run

On 2026-12-11 a run stopped the display manager for the dGPU power check and
then killed itself doing it, leaving the box with a working TTY and no GUI
session. The journal chain is unambiguous:

```text
sudo[2580]: system76 : COMMAND=/usr/local/libexec/gui-testing-privileged dm stop
systemd[1]: Stopping GNOME Display Manager...
systemd[975]: Stopped target GNOME X11 Session (session: pop).
systemd[975]: gui-testing-resume.service: Main process exited, code=killed, status=15/TERM
systemd[975]: Stopped Resume GUI testing pytest run after reboot.
at-spi2-registryd[1639]: X connection to :0 broken (explicit kill or server shutdown)
```

The resume unit carried `PartOf=graphical-session.target`, which makes it a
*dependent* of the session: stopping the session stops the unit, SIGTERMed the
pytest process inside it, and the cleanup handler that restarts the display
manager never ran. Linger keeps `user@<uid>.service` alive; it does nothing
about a hard unit dependency on the session target.

Three changes follow from that:

- the resume unit no longer declares `PartOf=`/`BindsTo=` on
  `graphical-session.target`. `WantedBy=` stays, because it is a weak
  dependency: the unit still starts with the session, and losing the session no
  longer stops the run.
- `_unit_survives_session_death` asks systemd (`systemctl --user show <unit>
  -p PartOf -p BindsTo`, unit name taken from `/proc/self/cgroup`) and refuses
  to stop the display manager if the run's own unit depends on the session,
  recording the reason. A dependency like this can also come from a unit someone
  else installed around the run, so it is checked rather than assumed fixed.
- `$PRIV_BIN dm stop` now arms a transient *system* one-shot
  (`gui-testing-dm-restore`, 15 min) that starts the display manager if it is
  still down. A run always restarts the session itself when its toggle finishes;
  the guard exists so that a run which dies while the session is down cannot
  leave the machine without one. It runs as root and outside the user manager,
  so taking the session down cannot take it down either.

Recovering by hand, if it ever happens again: the machine is fine — a reboot
brings the session back on its own, or without rebooting,

```bash
systemctl --user disable gui-testing-resume.service   # or ./pytest.sh --cleanup
sudo -n /usr/local/libexec/gui-testing-privileged dm start
```

Disable first: the resume unit is wanted by the session target, so starting the
display manager re-enters the run, which reaches the same check, which stops the
display manager again.

### A run that cannot arm autologin must not reboot

Later the same day a fresh run was started over SSH with `systemd-run --user`
(so that it would survive the disconnect) — and it should not have been started
at all. `./pytest.sh --cleanup` had revoked the sudoers grant minutes earlier,
and a non-interactive launch cannot re-install it, because `sudo` has nobody to
answer it there. Every failure in that setup is a warning, so the run began
anyway, and the journal shows what it did with no privileges:

```text
sudo[5237]: system76 : a password is required ; COMMAND=.../gui-testing-privileged write /etc/gdm3/custom.conf
pytest.sh[4818]:   [setup_autologin] enabled=False reason=could not write /etc/gdm3/custom.conf
pytest.sh[4818]: [brightness_reboot] rebooting now (graceful)
systemd-logind[843]: System is rebooting.
```

The reboot succeeded — polkit let a user in a transient unit order one, with no
sudo involved at all. Autologin did not. So the box came back at a greeter, the
resume unit (wanted by `graphical-session.target`) had no session to start in,
and the boot-time recovery unit, seeing a stale run marker and no live run, did
the one thing it is supposed to do: revoked the grant, removed the resume units,
declared the machine repaired. A zombie run with no privileges and no session
was left behind, and it had already rebooted the box once.

Recovery behaving that way is correct — the run really was dead. The fault is
that the run was allowed to start, and that it then rebooted a machine it had no
way to return to. So:

- `pytest.sh` refuses to start a reboot-capable run when the grant could not be
  established *and* does not already work, saying what to do instead (start it
  where sudo can prompt once). If an older grant still works, it is used and
  said so. `$PRIV_BIN enable` failing is now fatal too, for the same reason:
  autologin is how a rebooted run gets its session back.
- `harness.reboot.system.reboot()` asks `autologin_armed()` first — the
  manifest `AutologinManager` writes while autologin is armed — and refuses to
  reboot when it is not, rather than stranding the run. Teardown reboots, which
  happen after autologin has been restored on purpose, pass
  `require_session=False`.

The lesson for how these runs are launched: the first boot of a run needs a
terminal where sudo can prompt. Later boots are unattended by design, because by
then the grant, autologin and linger are all armed. Starting a run from SSH is
fine *after* that first boot has armed them — for instance right after a run
that already left the grant installed — but not as the way in.

One more note for whoever reads this on a machine that misbehaved: a run that
cannot get its session back is not the same as a run that crashed. The resume
unit being installed but never started, plus a run marker whose boot id is not
the current one, is the signature; `gui-testing-recover.service` has usually
already cleaned up by the time anyone looks.

### Arming once, then starting runs from anywhere

`./pytest.sh --setup-only` does the privileged half of a run setup and stops:
the helper and its root-owned snapshot, the sudoers grant, autologin, the
recovery unit, the panic-on-Oops guard and linger. Nothing is undone on exit -
the cleanup trap is deliberately not installed in that mode - so the run can
afterwards be started from a context that could never answer a password prompt:

```bash
cd ~/gui-testing && ./pytest.sh --setup-only          # one sudo prompt, at a terminal
systemd-run --user --unit=gui-testing-kickoff --collect \
  --setenv=DISPLAY=:0 --setenv=XAUTHORITY=/run/user/1000/gdm/Xauthority \
  --setenv=XDG_RUNTIME_DIR=/run/user/1000 \
  --setenv=DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
  --setenv=XDG_SESSION_TYPE=x11 --setenv=XDG_CURRENT_DESKTOP=pop:GNOME \
  --working-directory=/home/system76/gui-testing \
  ./pytest.sh system76-power                          # survives the ssh disconnect
```

The second command is a *user* unit, not the login session's scope, so stopping
the display server cannot stop the run - which is the trap from the section
above. It finds the grant already armed and says so (`note: could not refresh
the helper, but the grant from an earlier run works; using it.`); it installs
nothing as root, and instead checks that the recovery unit is enabled, since
that unit is the backstop for a run that dies without cleaning up after itself.
`./pytest.sh --cleanup` still undoes the whole thing.

Why the grant is sudo and not polkit: pkexec does work on this hardware, and it
does accept the test user's password (`==== AUTHENTICATING FOR
org.freedesktop.policykit.exec ==== Authenticating as: System76 (system76)`),
but it reads the passphrase from the terminal rather than from stdin, so it
cannot be driven from a script, and it authenticates per invocation - a run that
needs the helper on every one of twenty-five boots would need someone answering
each time. A polkit rule making the helper passwordless would be the same
standing grant as the sudoers file, in a syntax the harness does not speak.
Related surprise from the same incident: with an active local session for the
test user, polkit authorises `systemctl reboot` for that user with no
authentication at all - that is how an unprivileged run managed to reboot the
machine it had just failed to configure.

old `pkill -f system76-power` matched `pytest … tests/system76-power`, i.e. the
harness itself, and killed the run). The power toggle gets one 45 s attempt
instead of three 300 s ones, because a daemon that misses the first has already
wedged.

### Why the toggle is guarded rather than simply attempted

Evidence from the Pop!_OS 22.04 test box (System76 oryp11, coreboot firmware,
nvidia-open 595.104.02, `system76-power` 1.2.8 == upstream `master`):

- `system76-power graphics power` answers in ~2 ms with `on (discrete)`;
  `graphics power off` produced **four consecutive 300 s timeouts** with no
  stdout and no stderr in run `20261209T172526Z-2396bd`, then
  `graphics_power_set_timeout state=off`.
- The query's answer is not a power reading: `get_power()` returns whether the
  PCI device node *exists*, so "on" only means "not removed from the bus". The
  device was sitting in `D3cold` with `power/control=auto` the whole time.
- `set_power(false)` is an unconditional **PCI unbind followed by a remove**, and
  upstream carries the guard it does not have as a comment in that function:
  `// TODO: Don't allow turning off power if nvidia_drm modeset is enabled`.
  Pop!_OS boots with `nvidia-drm.modeset=1`, and its Xorg `OutputClass "nvidia"`
  binds the dGPU (`card1`) even in `hybrid`/`on-demand` mode — `fuser` shows
  Xorg holding `/dev/nvidia0`, `/dev/nvidiactl` and `/dev/nvidia-modeset`, with
  `nvidia` refcount 34. That is the same teardown that previously oopsed in
  `nv_drm_dev_unload → RevokeSubOwnership`.
- `set_power(true)` on this machine takes the `bios_vendor == coreboot` branch,
  which exists because of a firmware bug upstream labels a HACK
  (`system76/coreboot#274`, "drop after firmware with DGPU_PWRGD fix is
  released"): PM cannot be enabled too early after the dGPU is turned on or the
  system "will eventually lock up".
- Across every boot in the current journal, the daemon logs `Enabling graphics
  power` (its boot-time `auto_power`) and **never** `Disabling graphics power`,
  i.e. the off path has not completed on this machine in that window.

So the most likely reading is not a `system76-power` regression but an
interaction: the off path is a raw PCI unbind of a device the display server is
using, against a driver branch whose teardown blocks or faults instead of
refusing. The harness cannot fix that, and must not hide it — it refuses while
anything holds the device, stops the display manager first when it may do so
safely, and records the sysfs state on both sides of the attempt
(`discrete_gpu_state`, item phase `diagnose`, step `power_<state>`) so a hang or
a no-op is recorded as machine state rather than as a bare red row.

Useful controls:

```bash
# While debugging a run you intend to resume, or while a box is left armed
# between runs - leave all setup in place across a reboot:
sudo -n /usr/local/libexec/gui-testing-privileged keep-setup on
sudo -n /usr/local/libexec/gui-testing-privileged keep-setup status

# Repair immediately (unprivileged, uses the live sudoers grant):
sudo -n /usr/local/libexec/gui-testing-privileged recover
# Or when already root, from the repo:
sudo python3 -m harness.reboot recover

# Marker age limit (minutes), read by the unit:
sudo systemctl edit gui-testing-recover.service   # set GUI_TESTING_RECOVER_MAX_AGE_MIN
```

`keep-setup` is a file (`/var/lib/gui-testing/keep-setup`), so it survives the
reboot that makes it matter. `./pytest.sh --setup-only` sets it, because an armed
box with no run in progress is exactly the state where someone reboots the machine
by hand, and the boot-time recovery would otherwise read "no live run at this boot"
as "that run is over" and revoke the grant, autologin and resume units. That is what
ended a COSMIC run on 2026-12-11: a manual reboot during a graphics transition, then
`no sudo access` on resume, with the bundle and its ledger intact. Starting a real
run clears it again - a live run needs the recovery unit as its backstop - and
`./pytest.sh --cleanup` clears it. When it is set and no run marker exists, the unit
says so at boot and names the commands that undo it, since that combination is a
passwordless root grant with nothing using it, and `... privileged status` reports it
as `boot_recovery_hold`.

## Marking Reboot Tests

```python
import pytest

class TestGraphics:
    @pytest.mark.reboot
    def test_graphics_transition(self, artifacts):
        # This test may reboot the system
        ...
```

Only two markers carry behaviour: the program marker (auto-applied to tests under
`tests/<program>/`, see `conftest.py`) and `reboot`, which is what arms the
destructive-test gate and the resume bookkeeping. Everything else in
`pytest.ini` (`cli`, `gui`, `gnome`, `cosmic`) is for selection only.

To run one transition rather than the parametrized set, select it by node id:

```bash
./pytest.sh system76-power -k 'test_graphics_transition[integrated-hybrid]'
```

## State Persistence

The framework persists state across reboots using:
- **Artifacts directory** - Survives reboot, contains all test data
- **Resume marker** - Tells conftest this is a resumed run
- **Completed tests tracking** - Records which tests finished before reboot
- **Power/graphics state** - `handlers.system76_power.power_state` saves the
  original graphics mode and the switchable-graphics capability (it is
  application-specific, so it lives with the application package, not the
  generic harness)

```python
from handlers import system76_power
from handlers.system76_power import power_state
from handlers.system76_power import System76Power

# Save original state
h = System76Power()
power_state.save_original_graphics_mode_from(h)

# Restore later — True means a switch was ISSUED; the mode only changes on
# reboot, so the caller must reboot (conftest and pytest.sh both do).
power_state.restore_original_graphics_mode(h)
```

### Reboot confirmation and durable writes

`harness.reboot.system.reboot()` never claims success it cannot prove. Before
rebooting it records the kernel boot ID (`/proc/sys/kernel/random/boot_id`)
durably in three places: the run's persistent `reboot-marker`, the ephemeral
`/tmp/gui-testing-reboot-marker`, and `~/.local/share/gui-testing/boot-id`
(which lets no-run-dir calls like the end-of-session reboot confirm too).
After each attempted method it re-reads the boot ID; if no method ever changed
it — SysRq included — `reboot()` returns `False`.

`wait_for_boot()` likewise requires confirmation before returning `True`:
the current boot ID must differ from the recorded one, or the legacy marker
signature must hold (persistent marker present, `/tmp` marker gone). A system
that is up **on the same boot** gets a loud error and `False`, and every
reboot-aware workflow (`workflows/system76_power/{cli,gui}.py`) fails the
transition with a persisted `"reboot did not happen"` entry instead of
verifying against a machine that never rebooted.

All documents that must survive an abrupt `reboot(2)` issued moments later are
written through `harness.artifacts.manifest.durable_write_text()` (temp file →
`fsync` → atomic rename → directory `fsync`): manifests, phase-machine state
(`save_state`), the completion ledger and attempt counter (`resume.py`), the
reboot markers and boot-id file, `power_state` documents, and the recovery run
marker.

## Environment Variables

| Variable | Purpose |
|----------|---------|
| `GUI_TESTING_RESUME_RUN` | Path to run directory to resume |
| `GUI_TESTING_RESUMED` | Set to "1" for resumed runs |
| `GUI_TESTING_SETUP_DONE` | Set by pytest.sh after privileged setup |
| `GUI_TESTING_KEEP_REBOOT_SETUP` | Set to "1" to skip session cleanup (debugging) |
| `GUI_TESTING_RECOVER_MAX_AGE_MIN` | Marker freshness window for boot recovery (default 720) |
| `GUI_TESTING_ARTIFACTS` | Override artifacts directory |
| `RUN_DESTRUCTIVE_TESTS` | Enable/disable destructive tests (default: 1) |

## Manual Resume

If a reboot test is interrupted:
```bash
./pytest.sh --resume-run artifacts/2024-01-01_12-00-00
```

Or set environment variable:
```bash
GUI_TESTING_RESUME_RUN=artifacts/2024-01-01_12-00-00 ./pytest.sh
```

## Troubleshooting

### Autologin not working
- Check display manager configuration (gdm3, greetd, etc.)
- Verify user permissions
- Check `harness.reboot` logs

### Resume not triggering
- Ensure resume unit is installed
- Check systemd user services
- Verify run directory path

### Tests re-running after reboot
- Check `GUI_TESTING_RESUMED` is set
- Verify completed tests are recorded
- Check artifacts directory is accessible
- State written before a reboot is durable (`durable_write_text`); if the
  phase machine still rolled back to "start", check that the write happened
  *before* the reboot command (look for `[persist_state] saved ...` in the log)

### "reboot did not happen" failures
- The harness now refuses to verify post-reboot state unless the kernel boot
  ID actually changed. If a transition test fails with
  `error: "reboot did not happen"`, the machine genuinely never left the
  previous boot — check the reboot-chain output printed just before it
  (rc for each method) and whether the sudoers grant for the privileged
  helper is still installed.

### Cleanup issues
- Normally there is nothing to do: the boot-time recovery unit repairs any
  leaked autologin/sudoers/resume-unit state at the next boot once the run
  marker is older than 12 hours.
- To repair immediately: `sudo python3 -m harness.reboot recover`
  (or `sudo -n /usr/local/libexec/gui-testing-privileged recover` while the
  grant is still live). `cleanup-all` also nukes persistent reboot markers.
- Last resort by hand: `sudo rm -f /etc/sudoers.d/gui-testing` and
  `rm -f ~/.config/systemd/user/gui-testing-resume.service`.
- If the recovery unit keeps firing on a run you want to keep set up, hold it with
  `sudo -n /usr/local/libexec/gui-testing-privileged keep-setup on` (the file it
  checks is `/var/lib/gui-testing/keep-setup`).
