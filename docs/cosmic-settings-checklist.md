# COSMIC Settings regression checklist: what the harness can automate, and what it cannot

Source: <https://github.com/pop-os/cosmic-settings/blob/master/TESTING.md> - "a regression testing
checklist for COSMIC Settings and the COSMIC Settings Daemon".  It is **36 checkboxes in 14
subsections**.  This document is the item map: for each checkbox, the GUI action the harness would
take, the witness that proves it, and the verdict.  It is written from measurements on
`10.17.90.120` (Pop!_OS 24.04, COSMIC, `cosmic-settings 1.12.0`), not from reading the source.

## What was measured before any item was attempted

| fact | value | where |
| --- | --- | --- |
| accessibility tree | **none**. `busctl --user list` shows no AT-SPI name and `at-spi-dbus-bus.service` is inactive | 24.04 box |
| consequence | the checklist has to be driven by pixels + `dotool`, and proved out-of-band | - |
| settings pages | 11 sidebar labels OCR cleanly as words: `Network & wireless  Bluetooth  Accessibility  Desktop  Displays  Sound  Power & battery  Input devices  Applications  Time & language  System & accounts` | `runs/settings2` |
| navigation, witnessed | **7 of 7** clicks moved the page, `changed_px` 30k-80k each, 108 s for 10 pages | `runs/nav4`, `runs/nav5` |
| the witness itself | `~/.local/state/cosmic/com.system76.CosmicSettings/v1/active_page`, JSON, written by the app: `power`, `network-and-wireless`, `bluetooth`, `desktop`, `display`, `sound`, `input-devices`, `applications`, `time`, `system` | the same runs |
| stored ids | are **not** the sidebar labels (`displays` page stores `display`, `Input devices` stores `input-devices`) | the same runs |
| config surface | every setting is one file under `~/.config/cosmic/<app>/v1/<key>`, and a key only appears once it differs from the default - so "the file appeared / changed" is the witness, and deleting it is the cleanup | inventory |
| identity | a COSMIC app's header band is icons, not text (measured over 24 OCR settings for Cosmic Files), so identity comes from the `.desktop` `Name=` plus body words | `docs` in the side project |

## The geometry trap that had to be cleared first

The box gained a second output (which the Displays items require anyway):

```
eDP-1     enabled  Position 1920,0  Scale 200%  mode 3840x2400  Xwayland primary: true
HDMI-A-1  enabled  Position 0,0     Scale 100%  mode 1920x1080  Xwayland primary: false
```

`cosmic-screenshot` returns the **logical union** - a 3840x1200 frame - while `dotool`'s `mouseto`
normalises to the **focused output**, not to the frame.  Dividing frame coordinates by the frame
size therefore mis-aims every click: eight sidebar clicks changed 0-416 px each (hover highlights)
and `active_page` never moved, because a click aimed at frame `(2450,445)` landed 695 px away in
the page content.  Converting through the focused output (`layout.py`: subtract that output's
position, divide by its *logical* size) fixed it: 7/7 and 10/10.

Two rules follow, and both matter for the framework's `harness/dotool`:

1. frame-to-click conversion is per output, and the layout must be re-read from `cosmic-randr`
   rather than cached - the Displays items *change the layout by dragging*;
2. a click on an output other than the focused one is **unreachable** and must be reported as such,
   not aimed at a different screen.  `layout.to_norm` returns `reachable=False` and the harness
   sends nothing.

## Witnesses available on this machine (measured)

| area | witness |
| --- | --- |
| settings navigation | `CosmicSettings/v1/active_page` |
| wallpaper | `CosmicBackground{,.Dark,.Light}/v1/*`, `~/.local/state/cosmic/com.system76.CosmicBackground/v1/wallpapers`, plus a desktop pixel diff |
| dark/light, accent, roundness, density | `CosmicTheme.Mode`, `CosmicTheme.Dark`, `CosmicTheme.Light`, `CosmicTk` are all real namespaces in `~/.config/cosmic` (measured), but none of them had written a key at inventory time, and **which key holds accent / roundness / density is inferred, not located**. Gap 3 below is how they get pinned. |
| panel, dock, tiling | `CosmicPanel/v1`, `CosmicPanel.Panel/v1`, `CosmicPanel.Dock/v1`, `CosmicComp/v1/autotile_behavior` (present), plus a pixel diff in the panel/dock band |
| displays | `cosmic-randr list` (position, scale, mode, enabled) and `cosmic-randr mirror/position/mode/enable/disable/kdl` |
| sound | `wpctl status`, `wpctl get-volume`, `pactl list sinks`, `CosmicSettingsDaemon/v1/default_sink_name` |
| power | `com.system76.PowerDaemon` (active, `system76-power profile` = `Balanced`), `net.hadess.PowerProfiles ActiveProfile` = `balanced`, `CosmicIdle/v1/{screen_off_time,suspend_*}` |
| date & time | `timedatectl`, `CosmicAppletTime/v1/{military_time,first_day_of_week}` (both present) |
| hostname | `hostnamectl --static` (currently `pop-os`) |
| network | `nmcli`, `networkctl`, `rfkill` |
| bluetooth | `org.bluez` on the system bus, `bluetoothctl` |
| default apps | `xdg-settings`, `CosmicSettings.Shortcuts/v1` |
| panel applets | OCR of a per-output panel band, derived from `cosmic-randr` |

## Item map

Verdicts: **automatable** = harness actions plus an out-of-band witness; **partial** = the setting
can be applied and read back, but the "as expected" half needs something the harness cannot
produce; **blocked** = needs hardware or a device this box does not have.

### Network & Wireless - Wi-Fi (1)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| disconnect from and connect to a network | network page -> `Wi-Fi connections and connection profiles` -> the connected network -> Disconnect, then Connect | `nmcli -t -f DEVICE,STATE device`, `iw ctl link`, then re-connect and re-check | **automatable, but only with a disconnected runner**: this box's only link is Wi-Fi (`wlp131s0f0` connected, both ethernet adapters `unavailable` per `nmcli device`), so the test cuts its own ssh. Must be run detached (`systemd-run`) and collected afterwards. |

### Bluetooth (3)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| device connects | bluetooth page -> the device row -> Pair/Connect | `bluetoothctl info <mac>`, `org.bluez` `Connected` | **blocked**: adapter is powered (`Powered: yes`) but `bluetoothctl devices` is empty - nothing is paired or in range |
| paired device disconnect & reconnect | same row -> Disconnect -> Connect | same | **blocked** as above |
| paired device forget & reconnect | same row -> Forget Pair -> pair again | `org.bluez` device list before/after | **blocked** as above |

One device with a known MAC, left paired and charged near the box, turns all three into automatable
items.  The harness side is otherwise ready.

### Desktop - Wallpaper (2)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| clicking a different wallpaper switches to it immediately | desktop page -> wallpaper picker -> a thumbnail | `CosmicBackground*/v1/*`, the `wallpapers` state file, and a full-desktop pixel diff | **automatable** |
| leaving the page and coming back does not change the wallpaper | wallpaper -> another page -> back | same, before/after must be byte-identical | **automatable** |

### Desktop - Appearance (4)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| dark/light: COSMIC app switches immediately, GNOME app after restart | appearance page -> mode control | `CosmicTheme.Mode/v1/*`; for the "immediately" half, a pixel diff of an open COSMIC window; for the GNOME half, open a GTK app, switch, restart it, diff again | **automatable** (slow: the restart half needs a second pass) |
| accent colour | appearance page -> accent control | the config key that appears (namespace inferred as `CosmicTk`, key not yet located) + a pixel diff of a window's accent | **automatable** |
| roundness, and that it does not change colour mode | appearance page -> roundness control | the key that appears, plus asserting the colour-mode and accent keys are unchanged - the item says "does not affect other aspects of the theme", which is a second assertion, not a screenshot | **automatable** |
| interface density | appearance page -> density control | the key that appears + measured widget sizes before and after | **automatable** |

### Desktop - Panel (2) and Dock (4)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| enable tiling; "automatically hide panel" takes effect immediately | panel page -> tiling, then auto-hide | `CosmicComp/v1/autotile_behavior` (measured present), `CosmicPanel.Panel/v1/*`, and a pixel diff in the panel band (derived per output from `cosmic-randr`) | **automatable** |
| disable tiling; maximize a window; auto-hide still immediate | same, plus a maximize verb | same | **automatable** |
| enable tiling; "automatically hide dock" immediate | dock page -> the two controls | `CosmicPanel.Dock/v1/*` + pixel diff in the dock band | **automatable** |
| disable tiling; maximize; dock auto-hide immediate | same | same | **automatable** |
| changing position on screen | dock page -> position control | `CosmicPanel.Dock/v1/*` + the dock's measured position from a frame | **automatable** |
| all Style settings take effect as expected | dock page -> each style control | one sub-case per control, each with its own pixel witness | **automatable**, and it is *N* assertions, not one - the harness must enumerate the controls it found on the page |

`CosmicComp/v1/autotile_behavior` is measured present.  `CosmicPanel`, `CosmicPanel.Panel` and
`CosmicPanel.Dock` are measured namespaces with no written keys yet, so the exact key per control is
gap 3 below - and the pixel band witness does not depend on finding it.

### Displays (2)

Both need a second output, which the box now has. The page's own words were read by OCR:
`Drag displays to rearrange them`, `23.1" HDMI-A-1 external display`, `18.0" laptop display`,
`Enable display`, `Mirroring`, `Don't mirror`.

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| plug in a second display; rearrange by dragging | displays page -> drag one display tile onto another | `cosmic-randr list` positions before/after (`Position: 0,0` vs `1920,0`) | **automatable**. Note the recursion: dragging *changes the layout*, so the click geometry has to be re-read after the drag, not cached. |
| display mirroring works | displays page -> `Mirroring` | `cosmic-randr list` mirror state, plus identical content in both output halves of a frame | **automatable** |

### Sound (7)

Page words read: `Output volume`, `Output device`, `Balance Left Right`, `Amplification Allows
raising the volume to 150%`, `Applications`, `Device profiles`.  Devices measured: sink
`HDA Intel PCH Analog Stereo`, source `HDA Intel PCH Analog Stereo`, plus an `HDA NVidia` device, so
profile changes have something to change between.

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| output and input volume sliders work independently | drag each slider | `wpctl get-volume` on the sink and the source, and that moving one leaves the other's value alone | **automatable**; needs the drag verb on a slider |
| output balance works and is not reset by the volume slider | drag balance, then volume | `wpctl` channel volumes, asserted in that order | **automatable** |
| amplification toggles work | toggle amplification | `pactl list sinks` base volume / decibels above 0 dB | **automatable** |
| device profiles change and reflect on the main Sound page | profile control -> another profile | `pactl list cards` active profile + the page's own text after re-OCR | **automatable** |
| applications using sound appear on the Applications sub-page | start a stream (`pw-play` a wav), open the sub-page | the stream's presence in the page OCR and in `pactl list sink-inputs` | **automatable** |
| application volume/mute affects only the selected stream | set that stream's slider | that sink-input's volume changed, the others and the sink unchanged | **automatable** |
| closing a playback stream removes it from the sub-page | let the stream end | gone from both `sink-inputs` and the page OCR | **automatable** |

### Power & Battery (1)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| changing power mode takes effect and is reflected by the top panel applet | power page -> one of the four modes read by OCR (`Extended battery life`, `Balanced`, `Quiet performance and moderate power usage`, `High performance`) | `system76-power profile` (daemon active) **and** `net.hadess.PowerProfiles ActiveProfile`, plus OCR of the panel band for the applet icon | **automatable** - and this is the item where this harness already has system76-power coverage, so the GUI half and the CLI half meet here |

### Input Devices - Touchpad (2)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| all click behaviour settings work as expected | input devices page -> Trackpad -> each click-behaviour control | the config key each control writes (not yet located; found by act-then-diff of `~/.config/cosmic`) | **partial**: applying and reading back the setting is automatable; the "as expected" half needs finger events. The device is present (`i2c_designware.3-event-mouse`), but a uinput multi-touch device would have to be built first. |
| all scrolling settings work as expected | same, scrolling controls | same | **partial**, same reason |

### Applications (2)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| changing the default terminal affects Super-T | applications page -> default terminal | `xdg-settings` / the config key, then press Super-T and witness a terminal window appearing | **automatable** |
| global shortcuts in X11 applications work (e.g. Discord) | set a shortcut, then press it inside an X11 app | `CosmicSettings.Shortcuts/v1` for the setting; the effect needs an X11 client | **partial**: setting and read-back automatable; the effect needs an X11 app with a global shortcut. No Discord on the box, so it needs a chosen substitute, and the substitute must be recorded in the result so nobody reads it as Discord. |

### Time & Language - Date & Time (5)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| changing time zone works | date & time page -> time zone | `timedatectl show -p Timezone --value` (currently `America/Denver`) | **automatable** |
| 24-hour time takes effect in the Settings preview, the top panel and the lock screen | the 24-hour switch | `CosmicAppletTime/v1/military_time` (present, 5 bytes) + OCR of the panel clock + a capture while locked | **automatable for two of three**, then blocked on one question: does `cosmic-screenshot` return the lock screen rather than refusing? Not yet measured. |
| seconds take effect in the preview and on the panel | the seconds switch | panel clock OCR showing `HH:MM:SS` twice, one second apart | **automatable** |
| first day of week takes effect in the Calendar applet | the control | `CosmicAppletTime/v1/first_day_of_week` (present, 1 byte) + OCR of the opened calendar popover | **automatable** |
| turning date on/off for the applet works | the control | the config key + the panel clock OCR showing or hiding the date | **automatable** |

### System & Accounts - About (1)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| changing hostname works (check terminal prompt) | system page -> About -> device name | `hostnamectl --static` (currently `pop-os`) and a shell prompt captured from a terminal window | **automatable** |

## Tally

| verdict | count | of 36 |
| --- | --- | --- |
| automatable now, on this box, with an out-of-band witness | 28 | 78% |
| partial - setting applied and read back, the behaviour half needs something extra | 3 | 8% |
| blocked on hardware or a device | 3 | 8% |
| waiting on one measurement (lock-screen capture) | 1 | 3% |
| needing a detached runner because it cuts its own link | 1 | 3% |

The three blocked items are the Bluetooth ones: the adapter is powered, but `bluetoothctl devices`
is empty - nothing is paired or in range.  A pairable device left charged near the box takes that
list to zero, and the X11-shortcuts item becomes automatable once a substitute client is chosen and
named in the result.

## What has been built and proven since this map was written

Four tools, currently in the side project (`~/ui_detect_eval`) and destined for the framework as a
`harness/som` module plus `tests/cosmic_settings/`:

| tool | what it does | measured |
| --- | --- | --- |
| `layout.py` | `cosmic-randr` to Output objects, the logical union, per-output frame→`mouseto` conversion, and an **unreachable** verdict for a point on another output | 8 offline tests; reproduces the 695 px miss |
| `settings_app.py` | open COSMIC Settings, measure its window, re-read the layout every call | `frame_matches_layout: true` on a two-output box |
| `settings_nav.py` | walk the sidebar by OCR word, witnessed by `active_page` | **10/10** pages, `changed_px` 29k-80k each, 108 s |
| `settings_control.py` | act on one named control, with witness commands and a `~/.config/cosmic` diff before and after | power mode green, 24.6 s |

### Item 26 (Power & Battery) is green

> Changing power mode takes effect and is reflected by top panel applet. - the GUI and daemon half

```
click 'High performance'   -> system76-power profile      Balanced -> Performance
                            -> PowerProfiles ActiveProfile balanced  -> performance
--revert Balanced           -> both back; cleanup back_to_baseline; 24.6 s, 5 captures
```

`wrote_config: false` - power mode is daemon state, not a cosmic-config key, so a test for this
control must assert on the daemon.

### Two rules that only measurement could give

1. **A correct click often changes something somewhere else.** Clicking the `High performance`
   radio changed two 16x16 rings - `[2720,506]` newly filled and `[2720,449]` emptied - and neither
   box contains the aim point `(2768,511)`.  The framework's existing "a changed region must contain
   the aim point" check would have called this correct click a miss, so `effect_summary()` reports
   `changed_at_aim` *and* `changed_at_other_control`, and the witness commands carry the verdict.
2. **A control's indicator is not its label.** `Balanced` OCRs at x~2754 while its ring sits at x
   2720-2736, so matching a repaint to a control needs a row band (`row_band()`), not the word box.

Both are the same lesson the calculator runs taught in a different guise - `landed` is necessary and
not sufficient - now quantified on a settings page.

## Harness gaps to close before writing tests

1. **Per-step geometry re-read. Closed** by `settings_app.open_settings()`: the layout comes from
   `cosmic-randr` on every call, because the Displays items change the layout by dragging.  Still to
   do: re-read *within* a multi-step test, not only at launch.
2. **Focus is part of the state. Closed** in behaviour: `layout.to_norm` returns `reachable=False`
   and `click_frame` refuses to send, logging why.  Still to do: an explicit focus step (click the
   target window first) for anything that has to run on the non-focused output.
3. **Act-then-diff for config keys.** Several items' witnesses are config files that only exist once
   changed, so the harness needs a snapshot/compare helper: snapshot `~/.config/cosmic`, act, diff,
   and record the key that appeared as the evidence.
4. **Per-output panel and dock bands.** Applet witnesses need the band of *each* output, derived
   from `cosmic-randr`, not a fixed pixel strip - the same class of bug as the old hard-coded
   `1920` width in the side project.
5. **A detached execution path** for anything that drops the network.
6. **The drag verb, proved.** The Displays and Sound items are all drags (display tiles, sliders,
   balance).  A drag is `buttondown`, paced `mousemove`, `buttonup`; on two outputs the pacing has
   to be in the focused output's space.  Nothing in this checklist should be attempted until a drag
   is demonstrated with a witness.
7. **Lock-screen capture** must be measured before the lock-screen half of the 24-hour item can be
   claimed.
