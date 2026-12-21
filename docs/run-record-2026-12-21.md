# Run record - 2026-12-21 (24.04 full run, first 26.04 run)

Two machines were exercised today. One produced the verdict the reboot work was
aimed at; the other is a new target that failed in a way that turned out not to be
about the new release at all.

## Pop!_OS 24.04 / COSMIC - full run, destructive tests on

Run `20261221T171445Z-ac3976` on `10.17.90.120`, started with `RUN_DESTRUCTIVE_TESTS=1`
(the framework's default) after `./pytest.sh --setup-only` armed the sudoers grant,
autologin, linger, the kernel guard and the boot-time recovery unit.

```
Run status: failed
Pytest summary:  passed 64   failed 1   skipped 13   not_run 0   total 78
items: 41   manifest rows: 41   statuses: {'passed': 39, 'failed': 2}
evidence files named: 196   missing: 0   flagged: 0
artifact span: 2026-12-21T17:15:17Z .. 2026-12-21T17:53:11Z (0.63 h)
```

The number that answers the question this run was for: **15 boots** were taken by the
run's own reboot items and every one of the 78 collected tests still reached a verdict
- `not_run: 0`. That is the resume path (marker + resume unit + autologin + linger)
doing its job: the 12 CLI graphics transitions each cost a boot, and
`test_brightness_preserved_across_reboot` and the reboot-ladder self-tests passed.
Nothing was silently lost to a reboot, and `audit_bundle.py` found no evidence gaps.

The three failures are one product fault, already known and now reproduced again with
its bundle attached:

```
[FAILED] cli.graphics_transition.pre_power
[FAILED] cli.graphics_power                       (test_graphics_power, test_graphics_power_query_set)
```

`system76-power graphics power off` does not return; the daemon is left holding its
D-Bus name so the replacement instance exits with `name already taken on the bus`; the
old process ignores SIGTERM until the stop timeout and is SIGKILLed; and two kernel
workers (`kworker/14:1+usb_hub_wq`, `kworker/17:1+events`) sit in D state for the rest
of the boot. Only a boot clears it. See `docs/cosmic-platform.md` for the journald
sequence, which is identical on 26.04.

Everything else on the checklist that applies to this machine is covered: power
profiles (CLI and GUI, including the six GUI menu-row transitions), brightness, the
12 CLI transitions, idle protection, and the harness's own self-tests. 13 items are
capability skips, chiefly the 12 GUI graphics-mode transitions COSMIC has no panel for.

## Pop!_OS 26.04 - full destructive run, and one transition finding

Run `20261221T182038Z-004ef6` on `10.17.91.235`, same arming as the 24.04 box:

```
Run status: failed
Pytest summary:  passed 67   failed 4   skipped 13   not_run 0   total 84
items: 42   manifest rows: 42   statuses: {'passed': 37, 'failed': 5}
evidence files named: 196   missing: 0   flagged: 4
artifact span: 2026-12-21T18:21:09Z .. 2026-12-21T19:03:59Z (0.71 h)   boots: 13
```

So the reboot machinery holds on 26.04 too: 13 boots, `not_run: 0`, and the resume unit
brought the run back on every one of them.

The five failed items are two things, and the second is new to 26.04:

```
cli.graphics_power                            the wedge described above
cli.graphics_transition.pre_power             the pre-check item of the same path
cli.graphics_transition.hybrid_to_integrated    declared hybrid->integrated   before=hybrid  after=compute
cli.graphics_transition.nvidia_to_integrated    declared nvidia->integrated   before=nvidia   after=compute
cli.graphics_transition.compute_to_integrated   declared compute->integrated  before=compute  after=compute
```

`system76-power graphics integrated` does not produce `integrated` on this machine: every
request for integrated mode left the box in **compute** mode, which `audit_bundle.py` named
for itself ("claims a hybrid->integrated transition but measured 'compute'").  On 24.04 all
twelve CLI transitions passed, so this is a 26.04 difference rather than a harness difference,
and it is the reason `pre_power` - the item that parks the box in a known mode before the
wedge test - also failed.  The three failures are the same shape as each other, and the
bundle carries the before/after mode for each.

The four audit flags are all on the same theme (three `integrated_to_*` items that started in
`compute` because the previous transition had not landed where it claimed, plus one change
item with no command recorded), which is what the flags are for: the run's own verdicts say
"failed", and the flags say *why the sequence around them is untrustworthy*.

## Watching a multi-boot run (an operational lesson, recorded because I got it wrong)

A resumed boot runs pytest from the resume unit, so **the log the launch wrote goes
stale at the first reboot** - it ends with `Reboot in flight: leaving autologin...`
and nothing more. I read that as a stall and rebooted the box by hand, ten minutes
after the run had actually finished (`test_report.txt` written at 11:02, the `resume`
file empty, and `gui-testing-recover.service` correctly logging that no run was
active). The reboot was harmless but unnecessary.

The bundle, not the launch log, is the live view:

```bash
ls -t <run-dir>/items | head                 # what is being worked on now
ls <run-dir>/resume                          # present and non-empty while boots are pending
grep -oE "\[(PASSED|FAILED|SKIPPED)\]" <run-dir>/test_report.txt | sort | uniq -c
systemctl list-jobs                          # a queued job here explains any apparent stall
```

## Pop!_OS 26.04 - first run, and what it measured

Machine `10.17.91.235`: `XDG_CURRENT_DESKTOP=COSMIC`, `XDG_SESSION_TYPE=wayland`,
kernel 7.2.15, Python 3.14. Preflight passes -

```
frames: 2560x1600 px = 1707x1067 click space at 1.5x scale
platform: os_id=pop-26.04 flavor=popos open_clicks=[(0.955, 0.014)]
OK: the desktop responds to the harness (0.2329 >= 0.02)
```

and a non-destructive suite pass got to **51 passed / 1 failed / 26 skipped** before the
same power-daemon wedge stopped it. That single failure is `cli.graphics_power`, the
same fault as on 24.04, and on 26.04 its consequences were more visible: the wedged
daemon's restart job took the harness's own `gui-testing-dm-restore.service` and
`cosmic-greeter` with it, so the box lost its session while every `system76-power`
poll kept answering in seconds. The full text, including the `systemctl list-jobs`
output, is in `docs/cosmic-platform.md`.

After a graceful reboot the box came back by itself with a logged-in session (greetd
autologin), `No jobs running`, and `sudo -n` to the privileged helper working - so the
26.04 box is armed and usable; its full run is what remains.

## What changed in the harness today, and why

| change | measured reason |
| --- | --- |
| `harness/display/wayland.py` derives `DBUS_SESSION_BUS_ADDRESS` | `cosmic-screenshot` goes through the screenshot portal; with no session bus it hangs until the capture timeout and preflight blames the desktop |
| `setup.sh` installs `golang-go` before building dotool | dotool is Go; a fresh 26.04 box has no toolchain, so first-time setup died at `./build.sh: 14: go: not found` having installed nothing usable |
| `harness/dotool`: one `_finish()` with a deadline, replacing nine bare `proc.wait()` | a dotool from a brightness step stayed alive 15 minutes with its stdin open and no CPU while pytest waited on it |
| `systemd_job_queue()` recorded when a daemon restart fails to recover | a timed-out restart leaves a *queued job*; no unit property shows it, and that queue is what took the desktop away |
| the idle fixture refuses to run on the development workstation | a local unit run reached the fixture and printed `applied 3 COSMIC idle setting(s)` against the developer's own desktop before restoring them; verified refusing on this machine (`applied: []`) |
| `scripts/reboot_box.sh` walks the framework's helper grant, verb `reboot-graceful` | 26.04's `sudo-rs` cannot inherit a credential between calls, so the passwordless helper rule is the only portable route |
