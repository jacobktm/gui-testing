# Testing on COSMIC (Pop!_OS 24.04 and later)

**COSMIC has no graphics-mode control in its user interface at all.** On a COSMIC
machine, graphics mode is a CLI-only subject. That is a property of the desktop,
not a gap in the harness, and it is why 12 of the checklist items skip on this
platform by design while the other half of the same checklist rows still run.

Measured on a switchable Pop!_OS 24.04 laptop - Arrow Lake-U iGPU plus an NVIDIA
dGPU at `0000:01:00.0`, `cosmic-comp` + `cosmic-panel`, panel at 3840x2400 (16:10)
**at 200% scale**, so its logical size is 1920x1200, kernel
`7.2.15-76070215-generic`.

## What COSMIC actually shows

The top panel's right-hand cluster is: input sources (`US`), accessibility, screen
switch, volume, Bluetooth, Wi-Fi, battery, notifications, power. That is the whole
set, and the installed applets match it (`cosmic-applet-battery`,
`cosmic-applet-power`, `cosmic-applet-network`, `cosmic-applet-bluetooth`,
`cosmic-applet-notifications`, `cosmic-applet-time`, `cosmic-applet-workspaces`,
`cosmic-applet-status-area`, `cosmic-applet-input-sources`, `cosmic-applet-a11y`,
`cosmic-applet-tiling`, `cosmic-applet-osk`). None of them is a graphics-mode switcher.

The power surface is the battery applet. Clicked (dotool) and captured
(cosmic-screenshot), its menu reads:

```text
Battery               100%
------------------------------------------------
Battery               Reduced power usage and performance.
Balanced              Standard performance and battery usage.              check mark
High Performance      High performance and power usage.
------------------------------------------------
[display brightness slider]                    31%
[keyboard brightness slider]                    0%
------------------------------------------------
Discrete GPU is active and can reduce battery life
```

Three things worth recording from that frame:

- the profile list is here, and **the active profile is marked with a check tick at
  the right edge of its row** - not a bullet, not a highlight. A visual read of the
  COSMIC profile has to key on the tick;
- there is no mode control in the menu, in the tray, or in any installed applet;
- the desktop *does* report the discrete GPU - as the notice in the last line, a
  user-visible consequence of the dGPU being powered - but it is not a control and
  not what the harness reads. The harness reads `system76-power graphics` and sysfs
  (see [Testing Discrete GPU Power](graphics-power-off.md)), because a desktop
  notice is not a queryable state.

## What that means for coverage

| Checklist subject | On a COSMIC machine |
|---|---|
| Graphics mode transitions, driven from the CLI (12) | **Run.** Gated by hardware switchability only; `system76-power graphics` answers `nvidia` on this machine, so these are real coverage |
| Graphics mode transitions, driven through the GUI (12) | **Skip**, reason `no graphics-switching UI on this flavor` |
| Graphics mode visible in the desktop (`test_detect_graphics_mode`) | Runs, but the visual read is not required (`visual_required = False`) |
| Power profile query/set, CLI and GUI | Run - the menu above is the GUI surface |
| Discrete GPU power off/on | Runs, CLI only |

The flavor declares the capability (`supports_graphics_switching()`, on
`popos-24.04` and on `PopOSBaseFlavor` for releases with no dedicated flavor) and
the GUI tests ask for it through `_supports_graphics_ui()`
(`tests/system76-power/test_gui_profile.py`). The hardware gate is separate
(`probe_switchable`) - see [Checklist Coverage](checklist-coverage.md) for why the
two must stay separate.

A correct COSMIC run therefore reports 12 `[SKIPPED]` items and a passing overall
status. If it reports those items as failures, or reports them as *unresolved*, the
harness is wrong. If it runs them, the harness is worse than wrong: it would be
clicking positions on a desktop that has no such menu and calling the result a
product defect.

## A wedged power daemon blocks systemd's job queue, not just its own socket

Measured on the first 26.04 run (2026-12-21), in `cli.graphics_power`, whose bundle is
the evidence: `action/001-command_timeout.json`, `002-graphics_power_set_timeout.json`,
`003-power_daemon_restart.json`, `diagnose/001-power_off.json`, verdict `[FAILED]`.
The behaviour is the same wedge already recorded for 24.04 - `graphics power off` does
not return - but 26.04 shows what the wedge actually costs, in systemd's own words:

```
10:12:09 system76-power[12708]: [INFO] Enabling graphics power
10:12:09 system76-power[12708]: unable to create system service for org.freedesktop.UPower.PowerProfiles
10:12:09                        Caused by: name already taken on the bus
10:12:09 com.system76.PowerDaemon.service: Main process exited, code=exited, status=1/FAILURE
10:13:40 com.system76.PowerDaemon.service: State 'stop-sigterm' timed out. Killing.
10:13:40 com.system76.PowerDaemon.service: Killing process 8935 (system76-power) with signal SIGKILL.
10:15:10 com.system76.PowerDaemon.service: Processes still around after SIGKILL. Ignoring.
10:15:59 com.system76.PowerDaemon.service: Killed unit cgroup ... with SIGKILL
```

Read in order: the wedged old daemon kept its D-Bus name, so the *replacement* the
harness asked for exited immediately with `name already taken on the bus`; the old one
then ignored SIGTERM for the full 90 s stop timeout, and was still present after
SIGKILL - a task stuck in the kernel, which is what "does not return" means here.

The part that took the run down was not the daemon. While that unit was being torn
down, `systemctl list-jobs` showed

```
13553 com.system76.PowerDaemon.service   start   running
14498 gui-testing-dm-restore.service     start   running
14652 cosmic-greeter.service             start   waiting
14808 gpu-manager.service                start   running
```

so the harness's own display-manager restore unit and `cosmic-greeter` were queued
behind the daemon. `cosmic-greeter` had been stopped at 09:59:22 as part of the
graphics path and never came back: the session was gone, and for ~15 minutes the
harness kept issuing bounded `system76-power profile` polls (each returning in
seconds) against a daemon whose unit had a pending job. Bounded calls, unbounded
situation.

Two things follow, and neither is a polling-interval tweak:

- a daemon restart that times out leaves a *pending job*, which is a different state
  from "the daemon is not running"; the harness should read `systemctl list-jobs` when
  a restart times out and record it, because that single line turns a 15-minute
  mystery into a named blocker;
- when the display manager's restore is queued behind the thing being restarted, the
  run has lost the surface every later GUI item needs. Continuing to poll the daemon
  cannot fix that; the honest move is to stop, reboot (which is the harness's normal
  recovery on these boxes), and let the resume unit pick the run up - which is exactly
  what happened when the box was rebooted by hand: it came back with a session and
  `No jobs running`.

## Pop!_OS 26.04

26.04 ships the same COSMIC shell as 24.04, and that is now measured rather than
reported: the session's own environment says `XDG_CURRENT_DESKTOP=COSMIC` and
`XDG_SESSION_TYPE=wayland`, `cosmic-session` owns the display, and the kernel is
7.2.15 with Python 3.14.4 as the system interpreter. So it needs no dedicated
flavor: `pop-26.04` resolves to `PopOSBaseFlavor` (`matches = ["pop-"]`), which is
deliberately kept aligned with the most recent release - and the preflight on that
machine prints `platform: os_id=pop-26.04 flavor=popos`, which is that resolution
being exercised rather than asserted. The capability that decides coverage here
(no GUI graphics mode) is the same, so a 26.04 run should skip exactly the same 12
items. Add a `popos/pop26.py` only when that release actually differs in the
desktop.

The first preflight on a 26.04 System76 machine (2026-12-21) measured:

```
frames: 2560x1600 px = 1707x1067 click space at 1.5x scale
platform: os_id=pop-26.04 flavor=popos coord_source=(1707, 1067) open_clicks=[(0.955, 0.014)]
clicked (0.955, 0.014); changed fraction in (1727, 22, 2560, 694): 0.2329
OK: the desktop responds to the harness
```

so the fractional-scale coordinate chain (frame pixels vs click space) and the
dotool click path both work on COSMIC/26.04, as they did on 24.04. The machine is
hybrid (`system76-power graphics` → `hybrid`), so the 12 CLI transitions apply to
it and the 12 GUI ones are the expected skips.

Two 26.04-specific traps were found on the way there, and both are silent:

**`cosmic-screenshot` needs the session bus, not just `$WAYLAND_DISPLAY`.** It
sends the capture through the screenshot portal, i.e. over D-Bus. Driven from ssh
with `WAYLAND_DISPLAY` exported but no `DBUS_SESSION_BUS_ADDRESS`, it does not fail
and does not explain itself: it waits until the capture timeout, which reads as
"the desktop is unresponsive". The socket is at `$XDG_RUNTIME_DIR/bus`, so
`harness.display.wayland` now derives that variable when it is missing and the
socket exists, and the preflight went from `FAIL: cannot capture a frame:
screenshot command timed out after 10.0s` to OK with no other change. The tool's
own flags are the ones the harness already passes (`--interactive=false
--notify=false`; note the `=`, because clap treats `--interactive false` as an
unexpected argument), and the frame lands in `~/Pictures` as
`Screenshot_<date>_<time>.png` - 0.47 s for a 3.6 MB frame.

**`sudo` on 26.04 is `sudo-rs` 0.2.13, and its rules are not the ones from 22.04.**
Measured on that machine:

| form | result |
| --- | --- |
| bare `sudo` over ssh, no tty | `sudo: A terminal is required to authenticate` |
| `printf pw \| sudo -S id -u` | works |
| `sudo -A` with `SSH_ASKPASS` set | not used; sudo-rs wants `SUDO_ASKPASS` |
| `sudo -A` with `SUDO_ASKPASS` set | works |
| `sudo -S -v` then `sudo -n true` | **does not carry**: `interactive authentication is required` |
| `sudo -n /usr/local/libexec/gui-testing-privileged kernel-guard status` | works |

The last two rows are the ones that matter to this harness. A credential cannot be
cached once and reused, so anything that expects `sudo -n` to inherit an earlier
authentication fails; but a `NOPASSWD` sudoers rule works with no terminal at all.
That is exactly what `./pytest.sh --setup-only` installs, which is why the
framework's privileged helper - and not a raw `sudo` - is the right way to arm a
26.04 box. Arming it is the one step that still needs the credential, and it must
be supplied per call (`ssh -tt`, or `sudo -S` with the password on stdin).

Two smaller notes from the same first setup. dotool 1.6 is a Go program, and a
fresh 26.04 box has no Go toolchain, so `setup.sh` died at `./build.sh: 14: go: not
found` and left no dotool behind; it now installs `golang-go` when it is about to
build dotool. And the udev rule's effect was already visible on that box:
`/dev/uinput` carried an ACL entry for the user (`user:system76:rw-`), so dotool
could write it before `setup.sh` added the user to the `input` group - which is
worth knowing, because the group change needs a fresh login and its absence is not
always the reason input works or does not.

## Turning the discrete GPU off wedges the power daemon

Recorded on 2026-12-14 while the suite ran `cli.graphics_power` on this machine
(hybrid mode, on AC, no other user of the dGPU):

- `system76-power graphics power off` did not return; the harness's 45 s timeout
  fired, which matches what the same check showed on the 22.04 box, where four
  300 s timeouts were recorded with no stdout and no stderr.
- The machine explains itself in sysfs, which the harness snapshots before and
  after: `0000:01:00.0` was bound to `nvidia`, `power_state=D0`,
  `d3cold_allowed=1`, `nvidia` refcount 32 beforehand; afterwards the same device
  was **still in `D0`** with `driver=null` and the refcount down to 13. So the
  driver came off the device and the device never powered down.
- `com.system76.PowerDaemon.service` then sat in **`deactivating`**
  (`NRestarts=0`), and every power query blocked: `system76-power graphics`,
  `graphics power` and `profile` all printed nothing. `system76-power` never
  recovered; a boot did, after which `graphics` answered `hybrid` and
  `graphics power` answered `on (discrete)`.

Two things follow for the harness. The first is already in place: the failed
toggle is not left as a bare timeout, the bundle holds the sysfs before/after pair
plus the holding processes. The second is new: the daemon's own systemd state is
recorded in that diagnosis, and the restart the handler attempts is logged with
the unit state before and after. Discarding that output made the wedge
unattributable - the harness *had* restarted the daemon and it had not come back,
and nothing in the bundle showed a recovery had been attempted at all.

A run should not be surprised by this again in the middle of its remaining items:
with the daemon wedged, every later power query blocks until its own timeout, so
this item is best treated as the last of the graphics checks on a COSMIC machine.

## How the harness drives COSMIC



| Concern | Mechanism on COSMIC |
|---|---|
| Input | `dotool` through `/dev/uinput` (compositor-independent; X-only tools such as xdotool cannot work on a Wayland-only session). `setup.sh` builds dotool from a pinned tag and installs its udev rule; `dotoold` runs as a user service |
| Capture | `cosmic-screenshot --interactive=false --notify=false`, file found by watching the landing directory (`~/Pictures`) for a frame that appeared after the trigger. The notification is switched off because it lands in the corner of the next frame the vision model is asked about |
| Permission | The xdg-desktop-portal permission store is pre-granted for `com.system76.CosmicScreenshot` before the run, and `test_screenshot_permission` fails first and loudly if capture is unavailable |
| Autologin | The display manager is `cosmic-greeter` (`greetd --config /etc/greetd/cosmic-greeter.toml`). The harness writes a greetd `[initial_session]` block (`command = "start-cosmic"`, `user = <test user>`) - the same file the boot-time recovery unit restores |
| Idle and blanking | `CosmicIdle` config files rather than gsettings (see [Reboot Handling](reboot-handling.md)) |
| Display geometry and scale | `cosmic-randr` for the panel and the scale (`Scale: 200%`), GDK as fallback. See [Scale is part of the coordinate question](#scale-is-part-of-the-coordinate-question) |
| Session location | The compositor socket is found, not assumed: `$XDG_RUNTIME_DIR/wayland-<n>`. On this machine it is `wayland-1` |
| Preflight | `scripts/gui_preflight.py` clicks the flavor's open coordinate and measures whether a menu appeared, before the suite starts |

## The compositor socket has to be found

A run started from ssh has no session environment, so `WAYLAND_DISPLAY` is unset
even with a compositor running, and `cosmic-randr`, `cosmic-screenshot` and GDK all
answer `WaylandConnection(NoCompositor)`. The conventional name is not the real one
here: the socket in `/run/user/1000` is **`wayland-1`**, so hardcoding `wayland-0`
fails the same way. `harness.display.wayland.ensure_wayland_display()` takes the
environment's value when that socket exists and otherwise picks the lowest
`wayland-<n>` that is really a socket - `wayland-1.lock` is a lock file, and naming
it produces the same unhelpful error as naming nothing - then exports it for
subprocesses. Capture and `cosmic-randr` both work over ssh after that, which is how
these boxes are driven.

## Scale is part of the coordinate question

The panel is 3840x2400 **at 200%**: COSMIC lays the panel, tray and menus out in a
1920x1200 logical space and scales the result, while a screenshot is full physical
resolution. A coordinate has to be compared against the space it was measured in.

Declaring the coordinate source as `(1920, 1080)` - 16:9, the wrong aspect for this
panel - made `adjust_coords()` transform every COSMIC click. The click that should
open the tray menu moved from y=0.014 (34 px, where the icons are on a ~48 px panel)
to y=0.0063 (15 px, the panel's top edge). Nothing downstream can tell that apart
from a GUI test failing on a good desktop.

`get_coord_source()` for the COSMIC flavors therefore asks the machine - physical
size divided by the compositor's scale - instead of naming a release. Measured on
the box with **no vision model in the loop**: using the coordinate as a plain
fraction of the panel opened the menu (40% of the region below the tray changed) and
clicking the battery row made `system76-power profile` answer `battery`, a CLI
readback confirming the row was hit. The same click through the old transform
changed nothing.

`get_display_resolution()` no longer falls back to a made-up `(1920, 1080)`: when
cosmic-randr, xrandr and GDK all fail it raises, the workflow turns that into a
failed item reading `display geometry unknown: ...`, and the manifest records the
resolution, how it was obtained and the coordinate source beside it.

One correction to that arithmetic, found while measuring the profile rows on
2026-12-14: `get_display_resolution()` asks GDK first, and GDK already returns the
**scaled** size (1920x1200 on this panel), while `logical_resolution()` divided by
the scale factor again and reported a coordinate source of `(960, 600)` - a panel
size that exists nowhere on the machine. It changed no click, because 960x600 and
1920x1200 are both 16:10 and a same-aspect transform is the identity, which is
exactly the kind of wrong number that stays invisible until the two aspects
disagree. `logical_resolution()` now divides only when the geometry it was handed
is the physical mode from `cosmic-randr` (`3840x2400 @ 120.000 Hz (current)`), and
the box reports `(1920, 1200)`.

## A locked session is invisible to every available query

Worth recording because it cost the better part of an hour: that box sat at its
**lock screen** while every probe read "nothing happened".

- `loginctl` reports `LockedHint=no` - including for a session locked deliberately
  with `loginctl lock-session`;
- `cosmic-idle` owns `org.freedesktop.ScreenSaver` on the session bus but implements
  only `Inhibit`/`UnInhibit`, no `GetActive`;
- a screenshot of a locked COSMIC session contains **no panel at all**, so code that
  looks for a menu sees a desktop that has none.

So the harness asks the desktop instead of the session manager: `scripts/gui_preflight.py`
clicks the flavor's open coordinate and measures the changed-pixel fraction in the
region below it. On this machine an unlocked session reads **0.2428** against a 0.02
threshold; pointed at a session locked on purpose, the same click moved nothing past
the threshold and the preflight exited 1. `pytest.sh` runs it before a suite starts
and refuses to start when it fails, naming the possibilities (locked session,
injection not reaching the compositor, another release's coordinates) and keeping the
two probe frames. It also catches a missing Wayland socket, since capture and
geometry are part of the same check.

Idle protection is separate and already automatic: the `cosmic` idle backend writes
`screen_off_time`, `suspend_on_battery_time` and `suspend_on_ac_time` as `None`
under `~/.config/cosmic/com.system76.CosmicIdle/v1/` (cosmic-idle calls
`loginctl lock-session` and `systemctl suspend` off those timers), restores them on
cleanup, and `--cleanup` puts the machine back - which is why a box that has been
cleaned can lock itself again between runs.

## What the bundle records about the display

`manifest.json` gains a `display` block at run start, because every GUI coordinate in
the run was scaled from the flavor's coordinate source to the panel size and a
reviewer cannot judge a GUI verdict without knowing both:

```json
"display": {
  "wayland_display": "wayland-1",
  "wayland_note": "was '', found wayland-1 in /run/user/1000",
  "wayland_sockets": ["wayland-1"],
  "resolution": [3840, 2400],
  "geometry_source": "cosmic-randr",
  "os_id": "pop-24.04",
  "coord_source": [1920, 1200]
}
```

The same block also records what the X11 resolver answered (`x11_display`,
`x11_note`, `x11_sockets`).  On this machine it declines to claim the X socket it
finds: the box runs Xwayland inside the compositor, so that socket is not an X
session, and pointing a geometry query at it would describe the wrong display.  The
gdm machine, where it does claim one, is covered in
[Locating the session](gui-automation.md#locating-the-session-before-asking-it-anything).

## A reboot that never came back, reconstructed from the machine

The COSMIC box was unreachable from **2026-12-11 15:34:48 until 2026-12-14 09:59**,
in the middle of a run. Reconstructing it from the machine, not from memory:

- The last thing that run did was write the state of
  `cli.graphics_transition.nvidia_to_hybrid` (15:34:38, `phase: rebooting`) and
  invoke the privileged helper: `sudo ... gui-testing-privileged reboot` at
  15:34:48. Not the `hybrid->integrated` pair it is easy to misremember - that
  transition happened later and passed.
- Boot `c5a4acbe…` ends there. Its journal has **no shutdown sequence** after the
  sudo line, and `last -x` records **no `system down` record** for that boot.
  Neither of those is by itself proof of a hang, and the first draft of this section
  read them that way: the run's own log shows every reboot of this run went through
  `sudo -n … gui-testing-privileged reboot`, the helper's raw `reboot(2)` verb,
  which never gives systemd or logind the chance to stop services or write a wtmp
  record. Counting over the 30 boots in the window: **12 end with the initrd's
  `systemd-shutdown` records and exactly 12 `system down` wtmp records exist**, one
  per orderly boot; the other 18 stop at the sudo line.
- What separates the four lost boots from the fourteen abrupt ones that worked is
  only that they did not come back: **9.1, 20.2, 103 and 3984 minutes** of silence
  after the reboot was requested, each ended by someone forcing the power off. All
  four are abrupt-path boots. All twelve orderly boots were up again inside 30 s.
- Nothing was armed on that box, which the earlier version of this section assumed
  wrongly. The run's log carries no kernel-guard line at all - the guard postdates
  the run - and the machine's defaults still read `kernel.panic=0`,
  `panic_on_oops=0`, `softlockup_panic=0`, `hardlockup_panic=0`, `nmi_watchdog=0`,
  `hung_task_panic=0` with `hung_task_timeout_secs=120`. `efi_pstore` *is*
  registered as the pstore backend, so a panic would have been saved and, with a
  nonzero `kernel.panic`, would have rebooted the box by itself. A stall writes
  nothing to pstore, and the box boots
  `quiet splash loglevel=0 systemd.show_status=false`, so the panel showed nothing
  either: to whoever stood in front of it, the machine was simply black.
- So the machine hung inside the kernel's device shutdown - after the mode switch to
  hybrid had already written its configuration and regenerated the initramfs - and
  stayed hung until someone powered it on. Nothing the harness does *after* the
  reboot can shorten that, because it is below the point where any of its code runs.
- The run did survive it: the boot on Dec 14 resumed at attempt 12 with 18 items
  complete, finished `nvidia->hybrid`, continued through `hybrid->integrated` and
  the rest of the suite, and wrote its report.

All four stalls sit in the transition matrix, and joining the run's own artifacts
(each one stamps its UTC time, item id and command) to the journal's per-boot last
record names the mode change in flight:

| transition asked for | reboot requested | silent |
| --- | --- | --- |
| `nvidia -> integrated` | 2026-12-11T21:50:03Z | 9 min |
| `compute -> nvidia` | 2026-12-11T22:13:29Z | 20 min |
| `nvidia -> hybrid` | 2026-12-11T22:34:38Z | 3984 min |
| `hybrid -> integrated` | 2026-12-14T16:59:45Z | 103 min |

Eight other transition reboots in the same run came back in about 30 s:
`integrated->nvidia`, `integrated->hybrid`, `hybrid->compute`,
`compute->integrated`, `integrated->compute`, `compute->hybrid`, `hybrid->nvidia`,
`nvidia->compute`.  In every stalled case the mode change itself had already
succeeded - the artifact right before the silence is
`system76-power graphics <target> -> rc=0` - so the machine died on the way down,
not on the way to applying the mode.  What the four have in common is that they end
with the dGPU's binding changed underneath a session that was still using it (it
either loses the display or gains it); that is an observation from four samples, not
a diagnosis, and the transition matrix keeps walking every combination regardless.

The framework's part in this is now recorded rather than remembered: the boot-time
recovery writes `ABORTED-no-live-run.txt` into the bundle of a run whose machine
never came back, and that note states when the live run last refreshed its marker,
for how many minutes the machine was silent, whether either pstore location
(`/sys/fs/pstore`, and `/var/lib/systemd/pstore` where systemd parks a record on
the next boot) holds anything, and the last 15 journal records plus the last 10
kernel records of the boot that ended.  That last part is the useful one: whether a
boot reached systemd's shutdown sequence at all is the difference between "the
kernel stalled bringing itself down" and "something else froze first", and finding
it out by hand cost most of an hour of SSH and `journalctl`.

This run *did* resume, so that note was not written - the gap was simply invisible.
The resume wrapper now compares this boot against the newest file in the bundle and
writes `resume/outage.txt` when the machine was silent for 15 minutes or more, and
`scripts/audit_bundle.py` prints the run's artifact span and flags a gap over 30
minutes that no outage note explains. On that bundle the pair the check finds is
`2026-12-11T22:34:38Z items/cli.graphics_transition.nvidia_to_hybrid/state/001-state.json`
to `2026-12-14T16:59:06Z items/cli.graphics_transition.nvidia_to_hybrid/action/003-command.json`:
3984 minutes, inside one item, which a reviewer should not have to notice by
subtracting timestamps by hand.

What the harness changed because of all of this - which reboot a test asks for, the
rule that a shutdown already taken over by systemd is never issued another reboot,
the stall detectors armed moments before every reboot, and the journal evidence a
resumed run files in its own bundle - is in
[Reboot Handling](reboot-handling.md), under "Which reboot a test asks for".

## What COSMIC's power-menu rows actually occupy

`scripts/measure_menu_rows.py` measured this on the box on 2026-12-14, with no
model in the loop: reset the profile over the CLI, open the menu with the click the
flavor uses, click one y, read `system76-power profile` back.  Every y was tried
from two starting profiles (`battery` and `performance`), because with one reset a
miss on the row that reset names is indistinguishable from a hit.  Click-space y,
on a 1920x1200 logical panel:

| row | band (click-space y) | band in px |
| --- | --- | --- |
| Battery | 0.100 - 0.140 | 120 - 168 |
| Balanced | 0.150 - 0.180 | 180 - 216 |
| High Performance | 0.190 - 0.230 | 228 - 276 |
| (nothing) | 0.240 - 0.250 | - |
| brightness slider | 0.260 - 0.270 | backlight moved +230 |

`Coords.POP_24` now stores the band centres (0.12, 0.165, 0.21).  The values before
were 0.13, 0.18 and 0.24: the first two sat near the bottom edge of their row and
worked, **0.24 is in the dead zone between High Performance and the slider**.  That
is the whole explanation of the two `*_to_performance` GUI failures in the
2026-12-11 run: the CLI side of those same transitions passed, the model said the
menu showed no change, and the product was never asked - the click landed 36 px
below the row.  `balanced` and `battery` passing while `performance` failed is what
made it look like a refusal rather than a miss.

Re-run `scripts/measure_menu_rows.py` on any machine before trusting its rows: the
fractions are only transferable between machines with the same logical panel size
and theme, and `adjust_coords()` corrects aspect ratio, not layout.

## What has been exercised on that machine, and what has not



Exercised: `pytest.sh --setup-only` (helper, sudoers grant, greetd autologin, linger,
panic-on-Oops guard); autologin across a reboot - `cosmic-session` and `cosmic-comp`
came back unattended; the boot-time recovery unit's COSMIC restore path
(`[force_restore] /etc/greetd/cosmic-greeter.toml: has_initial_session=True` then
`cleaned`); capture, which produced the 3840x2400 frame quoted above; input
injection, which is what opened that menu, proven independently of the desktop by
toggling the caps-lock LED through `/dev/uinput`; the GUI preflight in both
directions (unlocked, and locked on purpose).

First full suite run started on this machine 2026-12-11 (`20261211T212903Z-b61b5b`).
Read its report expecting 12 `[SKIPPED]` GUI graphics-transition items: that is the
correct shape of a passing COSMIC run, not a shortfall.
