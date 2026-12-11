# Testing discrete GPU power off/on

The checklist item is "discrete graphics power state can be queried and set", and
one test covers it: `test_graphics_power_query_set` (item id
`cli.graphics_power`, see [Checklist Coverage](checklist-coverage.md)). This page
records what that item does in practice on the test hardware, because the harness
has to be written around those facts rather than around what the CLI's output
suggests, and because it is the most hazardous item in the suite.

Measured on a switchable System76 laptop (oryp-class), Pop!_OS 22.04,
`nvidia-open` 595.104.02, Intel iGPU plus NVIDIA dGPU at `0000:01:00.0`.

## The toggle works, but only when nothing holds the device

Run of 2026-12-11, item `cli.graphics_power`, with the display session stopped
first - which the harness does deliberately, see the hazard below:

```console
$ system76-power graphics power
on (discrete)                       # 19:52:24Z, the pre-check
$ system76-power graphics power off
                                    # 19:52:26Z, exit status 0
$ system76-power graphics power
off (discrete)                      # 19:52:36Z
$ system76-power graphics power on
                                    # 19:52:39Z, exit status 0
$ system76-power graphics power
on (discrete)                       # 19:52:49Z
```

Two things the test has to accommodate, both visible above:

- The state change is not instant. `off` returns and the new state is readable a
  few seconds later, so `set_graphics_power` waits (`time.sleep(10)`) before
  re-querying instead of racing the daemon.
- The answer is `on (discrete)` / `off (discrete)` on a switchable machine, never
  a bare `on`, which is why the comparison is
  [`_power_state_matches()`](../workflows/system76_power/cli.py) - first token,
  case-folded - rather than an equality check.

## What the CLI says is not the result

The item is verified by re-querying, never by the text the setter prints. Asked
once with the desktop session holding the dGPU in hybrid mode, the same command
printed success and changed nothing:

```console
$ system76-power graphics power off
Graphics power changed to off.  Reboot to take effect.
$ system76-power graphics power
on (discrete)
```

Not a timing artifact: the query after the `off` answered in 2.5-9 ms, and the
same answer came back on each of three separate boots (run
`20261210T213215Z-f2458f`, `verify` records at 16:03:15, 16:06:34 and 16:12:50),
with the device still bound to its driver:

```console
$ readlink /sys/bus/pci/devices/0000:01:00.0/driver
../../../../bus/pci/drivers/nvidia
$ cat /sys/bus/pci/devices/0000:01:00.0/power_state
D3cold
```

`D3cold` there is runtime power management doing its own thing; treating it as
"off" would have made a broken run look healthy. So the rule for this item is:
the CLI's exit status and wording are evidence about the *command*, and the
re-query plus `discrete_gpu_state()` are evidence about the *machine*. A check
that conflates them produces a red row that is really about the harness.

## The hazard: doing this under a live session can die the machine

Unbinding or powering off the dGPU while a process still has it open is not a
recoverable failure on this driver. The only kernel-level failure seen in this
work happened at that moment; from the journal of that boot:

```text
nvidia: module verification failed: signature and/or required key missing - tainting kernel
dgpu-drm: unregistered and no longer serving interrupts
[drm:ExitControlsGfpState [nvidia]] *ERROR*  ExitControlGfpState: Failed to exit GFP state on device 0000:01:00.0 status 0x0
nvidia-gsp:  FWVersion(01.00.84.00.12), ...
INFO: task gnome-shell:3048 blocked for more than 245 seconds.
INFO: task systemd-udevd:1440 blocked for more than 245 seconds.
```

followed by an unrequested reboot. `gnome-shell` and `systemd-udevd` were both
stuck for minutes in `nvidia`/`nvidia-gsp` code. It is one observation, and the
kernel that crashed (`6.12.0-100-generic #100-Ubuntu`) is not the one the machine
boots now (`7.2.15-76070215-generic`), so it is recorded as a hazard and a design
reason, not as a diagnosis. The run of 2026-12-11, which stops the session
before the toggle, took the same toggle with no oops at all.

So the workflow does not issue the command until the device is idle, and if it
cannot make it idle, it *skips the check with the reason recorded* rather than
attempting it - see `_make_dgpu_idle()` and `_display_can_stop_safely()` in
[`workflows/system76_power/cli.py`](../workflows/system76_power/cli.py). The
conditions, each of which was learned the expensive way:

- **linger must be on for the test user**, or stopping the display server takes
  the user's systemd manager, and the run inside it, down with it.
- **the run's own unit must not be a dependent of the graphical session** - the
  resume unit used to declare `PartOf=graphical-session.target`, and stopping the
  display server stopped the run that was testing it
  ([Reboot Handling](reboot-handling.md)).
- **the display manager must actually be armed to log the user back in** before
  anything reboots: a run that cannot get its session back does not start, and a
  run that has lost its session does not reboot again.
- **an Oops must reboot rather than freeze** (`panic_on_oops=1` for the duration
  of a run), because a freeze here looks from the network exactly like a machine
  nobody is attending, and the difference between "suspended, will resume" and
  "sat frozen for two hours" is the difference between a long run and a run whose
  evidence was never written.

## After the toggle, the session comes back on the next reboot, not on `dm start`

Worth knowing for anyone testing this by hand, and the reason `_restore_display`
waits, retries, and then says what it found. With the session stopped for the
toggle, starting the display manager again does not bring a session back:

```json
{"display_manager_started": true, "graphical_session_up": false, "waited_seconds": 200}
```

It returned only after a reboot - the "Reboot to take effect" in the CLI's own
message, applying to the display rather than to the profile. A run that has more
GUI work after this item must therefore expect a reboot between the toggle and
that work; the suite orders `cli.graphics_power` last for the same reason
(`conftest.py`, the `_sort_key` in `pytest_collection_modifyitems`).

## What the bundle keeps for this item

`items/cli.graphics_power/`:

- `action/` - every `system76-power graphics power [off|on]` invocation with its
  exit status, and the re-query that decided the verdict;
- `verify/` - the pre-check query;
- `restore/` - `display_session.json`: display manager started/restarted, whether
  a graphical session was actually up, `needs_reboot`, and how long it waited;
- `diagnose/` - written when the toggle goes wrong: `discrete-gpu-state.json` with
  driver binding, `power_state`, the driver's device lists, whether a display is
  driven, and whether the session came back, alongside the CLI output. This is
  the file that turns "the run failed here" into "here is the machine state at
  that moment".

## The machine this was measured on

```console
$ uname -r
7.2.15-76070215-generic
$ cat /proc/cmdline
initrd=\EFI\k-5dbcee50e9ee\initrd.img root=UUID=1c86ae2e-... ro quiet splash
loglevel=0 systemd.show_status=false nvidia-drm.modeset=1
rootflags=subvol=@overlay-testing
```

- no `system76_wmi_acpi.video_detect=` parameter is set, and that module is not
  loaded here - the loaded System76 modules are `system76_acpi` and `system76_io`;
- the root filesystem is a subvolume named `@overlay-testing`, so a result
  written to it may not be what the next boot reads back;
- there is no `/var/lib/system76-power/`, so where a mode or power state is meant
  to persist is itself machine-specific - check it before trusting a "did not
  persist" result.
