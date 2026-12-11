# Testing on COSMIC (Pop!_OS 24.04 and later)

**COSMIC has no graphics-mode control in its user interface at all.** On a COSMIC
machine, graphics mode is a CLI-only subject. That is a property of the desktop,
not a gap in the harness, and it is why 12 of the checklist items skip on this
platform by design while the other half of the same checklist rows still run.

Measured on a switchable Pop!_OS 24.04 laptop - Arrow Lake-U iGPU plus an NVIDIA
dGPU at `0000:01:00.0`, `cosmic-comp` + `cosmic_panel`, panel at 3840x2400 (16:10),
kernel `7.2.15-76070215-generic`.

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

## Pop!_OS 26.04

26.04 ships the same COSMIC shell as 24.04 (operator report), so it needs no
dedicated flavor: `pop-26.04` resolves to `PopOSBaseFlavor` (`matches = ["pop-"]`),
which is deliberately kept aligned with the most recent release. The capability
that decides coverage here - no GUI graphics mode - is the same, so a 26.04 run
should skip exactly the same 12 items. Add a `popos/pop26.py` only when that
release actually differs in the desktop.

## How the harness drives COSMIC

| Concern | Mechanism on COSMIC |
|---|---|
| Input | `dotool` through `/dev/uinput` (compositor-independent; X-only tools such as xdotool cannot work on a Wayland-only session). `setup.sh` builds dotool from a pinned tag and installs its udev rule; `dotoold` runs as a user service |
| Capture | `cosmic-screenshot --interactive=false --notify=false`, file found by watching the landing directory (`~/Pictures`) for a frame that appeared after the trigger. The notification is switched off because it lands in the corner of the next frame the vision model is asked about |
| Permission | The xdg-desktop-portal permission store is pre-granted for `com.system76.CosmicScreenshot` before the run, and `test_screenshot_permission` fails first and loudly if capture is unavailable |
| Autologin | The display manager is `cosmic-greeter` (`greetd --config /etc/greetd/cosmic-greeter.toml`). The harness writes a greetd `[initial_session]` block (`command = "start-cosmic"`, `user = <test user>`) - the same file the boot-time recovery unit restores |
| Idle and blanking | `CosmicIdle` config files rather than gsettings (see [Reboot Handling](reboot-handling.md)) |
| Display geometry | `cosmic-randr` via `get_display_resolution()`. A 16:10 panel against a 16:9 coordinate source is why right-anchored elements keep their pixel offset from the right edge in `adjust_coords` |

## What has been exercised on that machine, and what has not

Exercised: `pytest.sh --setup-only` (helper, sudoers grant, greetd autologin, linger,
panic-on-Oops guard); autologin across a reboot - `cosmic-session` and `cosmic-comp`
came back unattended; the boot-time recovery unit's COSMIC restore path
(`[force_restore] /etc/greetd/cosmic-greeter.toml: has_initial_session=True` then
`cleaned`); capture, which produced the 3840x2400 frame quoted above; and input
injection, which is what opened that menu.

Not yet exercised: the pytest suite itself on that machine. Expect 12 skips in a
first run.
