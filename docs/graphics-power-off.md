# `system76-power graphics power off` does not turn the GPU off

`TESTING.md` has the item "discrete GPU power off/on". On the test laptop - a
switchable System76 machine running Pop!_OS 22.04 with `nvidia-open` - the
command reports success and does nothing. This page is the evidence gathered so
far, and the recipe for collecting more of it, because the harness is not what
is wrong here.

## What the command says, and what the machine does

```console
$ system76-power graphics power off
Graphics power changed to off.  Reboot to take effect.
$ system76-power graphics power
on (discrete)
```

That reply is not a delay artifact: measured inside a test, the query after the
`off` returns in 2.5-9 ms, and the same answer comes back after a reboot with
the setting persisted (test of 2026-12-11, item `cli.graphics_power`, verify
records at 16:03:15, 16:06:34 and 16:12:50 - three separate boots).

Meanwhile the device is *not* off in the sense anyone would mean it. Read on
the same machine, minutes ago, with the daemon active:

```console
$ readlink /sys/bus/pci/devices/0000:01:00.0/driver
../../../../bus/pci/drivers/nvidia        # still bound to the driver
$ cat /sys/bus/pci/devices/0000:01:00.0/power_state
D3cold
$ cat /proc/sys/kernel/tainted
12288
```

`D3cold` is runtime power management doing its own thing; it is not what
`graphics power off` is supposed to produce, and it is why the report cannot be
answered by pointing at it. There is no `/var/lib/system76-power/` on this
system, so where the "off" is meant to be kept is itself part of the question.

## Two things the command has to do, and which one is missing

For "GPU power off" to mean anything on a switchable machine, two separate
things have to happen:

1. the *profile* changes, so the session manager and the app-indicator stop
   offering the dGPU, and a fresh process started with `__NV_PRIME_RENDER_OFFLOAD`
   does not get it; and
2. the *driver releases the device* - unbind `nvidia` from
   `0000:01:00.0`, or remove the module - so nothing can bring it back without a
   reload, and so a reboot applies the state the command promised.

The evidence says neither happened: the query still answers `on (discrete)`
immediately after the `off` and again after a reboot, and the device is still
bound to `nvidia`. A first step for whoever looks at it: run `system76-power
graphics power off`, then check `system76-power graphics power`, where the mode
is persisted (there is no `/var/lib/system76-power/` here), and
`readlink /sys/bus/pci/devices/0000:01:00.0/driver`.

The kernel command line matters for reproducing this. The boot that produced the
evidence above ran:

```console
$ uname -r
7.2.15-76070215-generic
$ cat /proc/cmdline
initrd=\EFI\k-5dbcee50e9ee\initrd.img root=UUID=1c86ae2e-... ro quiet splash
loglevel=0 systemd.show_status=false nvidia-drm.modeset=1
rootflags=subvol=@overlay-testing
```

- no `system76_wmi_acpi.video_detect=` parameter is set, and that module is not
  even loaded here - the loaded System76 modules are `system76_acpi` and
  `system76_io`; and
- the root filesystem is a subvolume named `@overlay-testing`, so whoever
  reproduces this should check they are not writing to a snapshot.

System76's power daemon does the mux/EGPIOD work on oryp-class hardware. If that
half is not running, the CLI still printing "changed to off" is the bug: it
claims an effect it did not produce.

## What it has to do with the crash

The only kernel-level failure seen in this work happened while this item was
running: shortly after `graphics power off` was issued, the journal from that
boot shows

```text
nvidia: module verification failed: signature and/or required key missing - tainting kernel
dgpu-drm: unregistered and no longer serving interrupts
[drm:ExitControlsGfpState [nvidia]] *ERROR*  ExitControlGfpState: Failed to exit GFP state on device 0000:01:00.0 status 0x0
nvidia-gsp:  FWVersion(01.00.84.00.12), ...
Call Trace: <TASK> ...
INFO: task gnome-shell:3048 blocked for more than 245 seconds.
INFO: task systemd-udevd:1440 blocked for more than 245 seconds.
systemd-logind: New seat seat0
```

followed by a reboot nobody asked for. `gnome-shell` and `systemd-udevd` were
both stuck for minutes, and the stack frames named are inside `nvidia` and
`nvidia-gsp`, so whatever they were waiting on, it was the driver talking to the
GPU's system processor.

Two cautions before this is over-read. It is one observation, from a run that
was mid-item, and the kernel that crashed was `6.12.0-100-generic #100-Ubuntu`
while the machine now boots `7.2.15-76070215-generic` - so confirm which kernel a
reproduction is on. What is worth reporting unchanged: the only crash in this
work happened at the moment the GPU-power-off path ran, on a machine where that
path does not produce its userspace effect either.

## How the harness behaves around this

The harness treats a failed `graphics power off` as a product failure and keeps
going, and to keep "keep going" honest it now checks four things, all of them
written for this bug:

- **the dGPU must still be bound to a driver, and the display must still be
  driven by something** after the command. If the command *did* unbind the
  driver, the harness restores it before resuming the run, and says so:
  `WARNING: ... unbound the dGPU driver; rebinding ... so the session can be
  restored`. If the device is left bound to `nvidia` but the display is dead,
  it names the product finding rather than blaming the next failure:
  `the discrete GPU is still bound to its driver, so the session cannot be
  restored: the "graphics power off" under test did not turn it off`.
- **the run's own unit must not depend on the graphical session** before the
  display server is stopped, or stopping it would kill the run that is testing
  it (see `docs/reboot-handling.md`).
- **a reboot is only attempted if the display manager is actually armed to log
  the user back in.** A run that cannot get its session back does not start, and
  a run that has already lost its session does not reboot again.
- **an Oops reboots instead of freezing** (`panic_on_oops=1` for the duration of
  a run), because a freeze in this area looks from outside like a machine that
  stopped answering its network, and the difference between "the run is
  suspended, come back later" and "nobody pressed the power button for two
  hours" is the difference between a lab run and a lab run with a bug report
  that has no evidence in it.

The `off` attempt preserves `diagnose/discrete-gpu-state.json` - driver binding,
`power_state`, the driver's device lists, whether a display is driven, and
whether the session came back - plus the CLI output and the post-reboot profile.
That file is the thing to attach to an upstream report.
