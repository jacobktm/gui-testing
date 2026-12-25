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
| sound | `pactl get-default-sink`, `pactl list sinks`/`sources` (per-channel `Volume:`, `Balance:`, `Mute:`, `Base Volume:`), `~/.config/cosmic/com.system76.CosmicAudio/v1/amplification_*`, `CosmicSettingsDaemon/v1/default_sink_name`.  `wpctl` is answered by the probe for comparison and is the weaker of the two: `wpctl inspect` gives `audio.channels = "2"` and no per-channel numbers |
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
| enable tiling; "automatically hide panel" takes effect immediately | **Super+Y** (`ToggleTiling`, session state - tiling writes **no** config key, so `CosmicComp/v1/autotile_behavior` is not the witness), then Desktop -> Panel -> `Automatically hide panel` | `com.system76.CosmicPanel.Panel/v1/autohide` (`Never` <-> `OnOverlap`), tiling from the window's box width (1911/1920 on 24.04, 1706/1707 on 26.04 vs 1032 floating), and a pixel diff of the panel strip **on the output the window is on** - measured 22771 px on 24.04, 18149 px on 26.04, `cosmic-panel` pid unchanged | **automated, passed on 24.04 and 26.04** (`test_panel_autohide.py`) |
| disable tiling; maximize a window; auto-hide still immediate | tiling off, then **Super+M** (`Maximize` - Super+Up is `Focus(Up)`, not maximize), then the switch | same; the maximized box measures `[1920,32,1920,1168]` on 24.04 and `[2560,32,1707,1035]` on 26.04, and the strip diff across the switch is 3324 px / 3507 px | **automated, passed on both** |
| enable tiling; "automatically hide dock" immediate | **Super+Y**, then Desktop -> Dock -> `Automatically dock hide` | `com.system76.CosmicPanel.Dock/v1/autohide` + a pixel diff of the dock strip (`edge="bottom"`, one output): 63355 px on 24.04, 58376 px on 26.04 | **automated, passed on both** (`test_dock_autohide.py`) |
| disable tiling; maximize; dock auto-hide immediate | same, with Super+M | same: 10857 px on 24.04, 11034 px on 26.04 | **automated, passed on both** |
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

Page words read (probe `20261225T012201Z-da3269`, 24.04, with the line each sits on):
`Output volume 40` (y 298), `Output device` (y 348), `Balance Left —●— Right` (y 397, **no number on the row** -
its ends are the words), `Amplification` (y 440) with its caption `Allows raising the volume to 150%`,
`Input volume 100` (y 555), a second `Amplification` (y 648), `Applications` (y 734), `Device profiles` (y 806).
No `Mute` word anywhere on the page, so a mute control there is icon-only and belongs to the set-of-mark path.
Devices measured: two sinks (`alsa_output.pci-0000_01_00.1.hdmi-stereo` and `…80_1f.3.analog-stereo`) and the
matching sources, so profile changes have something to change between - and the row under test has to be compared
with the device `pactl get-default-sink` names, not with whichever alias resolves.

The witness is **`pactl`, not the `wpctl` this table used to predict**: `wpctl inspect @DEFAULT_AUDIO_SINK@` on
this box answers `audio.channels = "2"` and nothing else channel-shaped, while `pactl list sinks` answers per
channel (`Volume: front-left: 26214 / 40% / -23.88 dB, front-right: …`), plus `Balance:`, `Mute:` and
`Base Volume:`.  `harness/cosmic/audio.py` is the one reader of it.

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| output and input volume sliders work independently | press each row where its value belongs, then drag if the press missed | the row's printed percent against `pactl`'s per-channel percent, and that a press on one row leaves the other device's percent alone | **automated** as `added.sound_output_volume`, `added.sound_input_volume`, `added.sound_volumes_independent` (`tests/cosmic-settings/test_sound_volume.py`) |
| output balance works and not reset by the volume slider | press the balance row to one side, then drive the volume row | `pactl`'s **two channel percents** and its `Balance:` - asserted in that order, and the channel *ratio* has to survive the volume change | not automated yet: the row prints no number, so the aim has to come from the track's ends and the assertion has to compare channels, not a percent |
| amplification toggles work | press the row's label (measured: the label at `[815, 448]` is the point that acts) | **`~/.config/cosmic/com.system76.CosmicAudio/v1/amplification_sink`**, whose value flips.  The witness this table predicted - `Base Volume:` moving above 0 dB - **does not move**: measured 2026-12-25, a click that wrote `amplification_sink: true` left `Base Volume: 65536 / 100% / 0.00 dB` and both channel volumes exactly as they were.  What the switch raises is the ceiling the volume row may reach, which is what its caption says | **automated** as `added.sound_amplification_switch` and `added.sound_amplification_ceiling` (`tests/cosmic-settings/test_sound_amplification.py`) |
| device profiles change and reflect on the main Sound page | profile control -> another profile | `pactl list cards` active profile + the page's own text after re-OCR | **automatable** |
| applications using sound appear on the Applications sub-page | start a stream (`pw-play` a wav), open the sub-page | the stream's presence in the page OCR and in `pactl list sink-inputs` | **automatable** |
| application volume/mute affects only the selected stream | set that stream's slider | that sink-input's volume changed, the others and the sink unchanged | **automatable** |
| closing a playback stream removes it from the sub-page | let the stream end | gone from both `sink-inputs` and the page OCR | **automatable** |

Two locator facts this page settled, because both would have produced a confident wrong verdict:

* **the two volume rows share the word `volume`** (x 855 on the output row, x 843 on the input one), so a row must
  be named as the whole phrase - `Output volume`, `Input volume`.  Asking for `Volume` takes the leftmost token,
  which is the input row: an "output volume" test written that way would have driven the microphone and reported
  success;
* **two rows carry the single word `Amplification`**, at y 440 and y 648, both at the same x.  The band locator
  takes the topmost and says so in its note, and the verdict is confirmed by **which key moved** - the output row
  writes `amplification_sink`, the input row `amplification_source`.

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
| changing hostname works (check terminal prompt) | system page -> About -> the **pencil icon** on the `Device name pop-os` row.  Clicking the row's *label* does **not** focus the entry: it puts the caret in Settings' search field, and the content area becomes search results (`Hardware model` leaves the page) - that is what made an earlier red look like a product fault.  Commit with **Tab**; Enter activates a control on this page | `hostnamectl --static` `pop-os` -> `pop-os-gt` and back, plus the row's own band: 332 px repainted on 24.04 (aim x 3303), 383 px on 26.04 (aim x 3624).  The terminal-prompt half is **not** witnessed by the test - it records the shell prompt as a follow-up rather than asserting it | **automated, passed on 24.04 and 26.04** (`test_system_hostname.py`) |

## Tally

| verdict | count | of 36 |
| --- | --- | --- |
| automatable now, on this box, with an out-of-band witness | 28 | 78% |
| partial - setting applied and read back, the behaviour half needs something extra | 3 | 8% |
| blocked on hardware or a device | 3 | 8% |
| waiting on one measurement (lock-screen capture) | 1 | 3% |
| needing a detached runner because it cuts its own link | 1 | 3% |
| **of the 28: asserted by the suite, and green on 24.04 and 26.04** (items 7, 11, 12, 13, 14, 26, 36) | 7 | 19% |

The last row is a subset of the first, not an extra category.  Those seven ids are asserted end to end today
and the run record and `docs/checklist-coverage.md` carry their numbers.  Two more ids are asserted but do
**not** pass, and stay visible rather than being moved to a skip: item 32 (`time.twenty_four_hour_everywhere`)
is green in the Settings preview and **red on the 24.04 panel**, where the clock kept reading `12:15PM` at 2 s,
20 s and 45 s after the toggle while the same read passes on 26.04; and item 33
(`time.seconds_in_preview_and_panel`) skips as a recorded gap because no seconds control could be found on the
Date & time page.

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

## Issue regression probes

cosmic-settings has ~71 open issues plus a long closed list, and one label the maintainers use -
`needs-testing` - that says "please lock this in".  Probes below are written against **an issue's
own steps**, so they are red while the bug is present and green once it is fixed.  Four have been
run on the 24.04 COSMIC box (`10.17.90.120`, `cosmic-settings 1.12.0`); the rest are the map.

| issue | what it reports | the probe | witness | measured / expected |
| --- | --- | --- | --- | --- |
| [2006](https://github.com/pop-os/cosmic-settings/issues/2006) `bug`, `needs-testing` (closed) | pressing a digit with a shortcut selected crashed the app | sidebar `Input devices` → row `Keyboard` → row `View and customize shortcuts` → category `System` → a shortcut row → press `1` | `pgrep -x cosmic-settings` before and after, plus the page still having words | **green**: 1→1 process, 65 words after, 47,857 px changed by the key. The frame after the press shows a **`Replace`** conflict popover, which is the proof the recorder was live - the state the crash needed |
| [1573](https://github.com/pop-os/cosmic-settings/issues/1573) (closed) | no default selection visible for Click Behavior / Scrolling | `Input devices` → `Touchpad`, then count filled radio marks per group band | one filled 16x16 accent disc per radio group (an unselected radio draws no accent at all) | **green**: one disc in each band, `[2720,612]` and `[2720,909]`, area 176 each |
| [1102](https://github.com/pop-os/cosmic-settings/issues/1102) (closed) | the Displays page showed no connected monitors at all | `Displays`, then compare tiles to `cosmic-randr list` | tiles/tabs on the page vs the compositor's enabled outputs | **green**: 2 tiles for 2 enabled outputs. Observation, not an assertion: the built-in's tab reads `18.0" laptop display` with no `eDP-1` in its text |
| [889](https://github.com/pop-os/cosmic-settings/issues/889) (closed) | display tiles should be numbered from 1, and screens identifiable | same page, read the tile digits | OCR of the digits inside the tiles | **not yet witnessed**. The tiles visibly show `1` and `2` in the capture, but the OCR pass returned no digit tokens there, so this build looks fixed while the probe cannot say so |

### The accent rule, which the probes nearly got wrong

The first version of the radio check looked for cyan pixels.  That is wrong twice over: the accent
is a **user setting** (issue [2357](https://github.com/pop-os/cosmic-settings/issues/2357) is about
it resetting), and a witness that breaks on a theme change fails *silently* - it reports "nothing is
selected" for a page that is drawing correctly.  So `accent.py`:

* `configured_accent()` asks the config.  Measured on this box: **no accent key is written at all**
  (8 keys exist under `~/.config/cosmic`, none theme-related), so the answer is `stored: false` - the
  default is in effect.  Which key the Appearance accent control writes is still unlocated; the act-then-diff probe on that page is how it gets pinned, and that probe is also the 2357 test.
* `dominant_accent()` asks the frame: the modal saturated hue inside a UI box *is* the accent in
  use (measured `rgb(60,123,134)`, hue bin 94).
* `accent_marks()` matches by **hue, not colour distance** - COSMIC draws switches with a gradient,
  so one switch is not one RGB, and a colour tolerance that works on cyan clips bars on another
  theme.  A filled radio is then a disc (16x16, ≥55% fill, ≥60 px); an on switch is a bar
  (48x24); a window border is neither, which is what the first version got wrong.
* every run logs `describe()` - the colour and whether it was derived - so a reader can see what a
  check assumed instead of having to trust it.

`fixtures/touchpad_radio_groups*.png` pin this: the same measured page, one copy with its hue
shifted to a red accent, and the same two discs are found in both.

### Probes worth writing next, by issue

| issue | the test in one line | verdict for the harness |
| --- | --- | --- |
| [2178](https://github.com/pop-os/cosmic-settings/issues/2178) open | set 24-hour time, change region, the panel clock must still be 24-hour | **automatable, expected red now**: `CosmicAppletTime/v1/military_time` + panel-band OCR, which already reads `Dec 21, 1:53PM` on both outputs |
| [2357](https://github.com/pop-os/cosmic-settings/issues/2357) open | set an accent, click the neighbouring appearance controls, the accent must survive | **automatable, expected red**, and it is also how the accent config key gets located |
| [2330](https://github.com/pop-os/cosmic-settings/issues/2330) open | the accent swatch list must not contain duplicate colours | **automatable**: enumerate swatches by shape, dedupe by colour |
| [2352](https://github.com/pop-os/cosmic-settings/issues/2352) open | adding a startup app must not blank the page | **automatable**: word count in the content box after the add; a blank page is a low word count, which is exactly what OCR measures |
| [2331](https://github.com/pop-os/cosmic-settings/issues/2331) open | the display rectangle must survive the smallest resolution | **automatable**, and it is a drag/dropdown test: `cosmic-randr mode` state + the tile still present |
| [2350](https://github.com/pop-os/cosmic-settings/issues/2350) open | the Sound page must show the Input section | **automatable canary**: the page's words must contain the input section whenever `pactl list sources` is non-empty |
| [2324](https://github.com/pop-os/cosmic-settings/issues/2324) open | changing a special-character option must not switch the keyboard layout back to the primary | **automatable**: two layouts configured, then `CosmicComp/v1/xkb_config` before and after |
| [2301](https://github.com/pop-os/cosmic-settings/issues/2301), [2239](https://github.com/pop-os/cosmic-settings/issues/2239), [2287](https://github.com/pop-os/cosmic-settings/issues/2287) closed | search + navbar toggle, navbar toggle with a sidebar open, absurd window size | **automatable crash family**: the steps, then process-alive plus content-word-count witnesses. 2287 needs the drag/resize verb |
| [2316](https://github.com/pop-os/cosmic-settings/issues/2316) closed | an already-added startup app must not appear in the Add list | **automatable**: add one, reopen the picker, the app's name must not be in the list |
| [1628](https://github.com/pop-os/cosmic-settings/issues/1628) closed | typing special characters into a field must work | **automatable**: type into the hostname/device-name field, then OCR the field and `hostnamectl --static` |
| [2179](https://github.com/pop-os/cosmic-settings/issues/2179) closed | a "show day of week" toggle must take effect in the panel clock | **automatable**: config key + panel-band OCR (the band already reads `Dec 21, 1:53PM`) |
| [2283](https://github.com/pop-os/cosmic-settings/issues/2283) closed | the icon-theme row must show the theme that is actually set | **automatable**: the row's text vs the configured icon theme |
| [1660](https://github.com/pop-os/cosmic-settings/issues/1660) closed | volume must not reset to 100% at every boot | **automatable with the reboot ladder**: `wpctl get-volume` before reboot, after boot, assert preserved |
| [1434](https://github.com/pop-os/cosmic-settings/issues/1434) `needs-testing` open | the Panel page's `Show on display` must not be empty after a monitor goes away | **automatable with care**: `cosmic-randr disable HDMI-A-1` instead of a cable pull, then read the dropdown, then re-enable. Needs the recovery path written down first, because disabling an output changes the click geometry under the harness |
| [1408](https://github.com/pop-os/cosmic-settings/issues/1408) `needs-testing` open | the "confirm monitor change" dialog must be clickable | **automatable**: `cosmic-randr mode` to trigger it, then find and click `Confirm`, witness = the mode stuck |
| [773](https://github.com/pop-os/cosmic-settings/issues/773) `needs-testing` closed | cosmic-settings must not eat CPU when bluetoothd cannot start | **automatable but invasive**: mask `bluetoothd`, open the Bluetooth page, sample CPU. Reversible with `systemctl unmask` |
| [636](https://github.com/pop-os/cosmic-settings/issues/636) closed | Mouse primary-button swap must work as expected | **partial**: the setting and its key are readable; the behaviour needs a real mouse |

## Harness gaps to close before writing tests

1. **Per-step geometry re-read. Closed** by `settings_app.open_settings()`: the layout comes from
   `cosmic-randr` on every call, because the Displays items change the layout by dragging.  Still to
   do: re-read *within* a multi-step test, not only at launch.
2. **Focus is part of the state. Closed** in behaviour: `layout.to_norm` returns `reachable=False`
   and `click_frame` refuses to send, logging why.  Still to do: an explicit focus step (click the
   target window first) for anything that has to run on the non-focused output.
3. **Act-then-diff for config keys. Closed** by `settings_control.snapshot_config()` /
   `diff_config()`: snapshot `~/.config/cosmic` and `~/.local/state/cosmic`, act, diff, and record
   the key that appeared.  Measured so far: power mode writes **no** key (it is daemon state), and no
   accent key exists on a box where the accent was never changed - which is why the diff has to be
   reported even when it is empty.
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
8. **Never assume a colour.** The accent is a user setting, so a check that looks for cyan fails
   silently on another theme - it reports "nothing is selected" for a page drawing correctly.
   `accent.py` reads the configured accent when one is written and otherwise derives the modal
   saturated hue from the frame, matches marks by **hue** rather than colour distance (COSMIC
   gradients switches, so one switch is not one RGB), and logs the colour it used.  Pinned by two
   fixtures of the same measured page in two accent colours.
9. **A section heading is not a control.** COSMIC settings pages put a bold heading above a
   container whose rows carry chevrons; clicking the heading changes ~100 px of hover and nothing
   else.  Navigation must target the row's own words (`View and customize shortcuts`, not
   `Keyboard shortcuts`), aim across the row's middle, and record the frame delta of each hop so a
   dead click is visible in the evidence instead of being carried forward as progress.
10. **A regression probe has to be able to fail on the buggy build.**  The 2006 probe reaches the
    shortcuts page, selects a row and presses a digit, and the app survives - but "survives" is only
    a regression test if the same steps crashed the affected build.  The frame after the press shows
    the `Replace` conflict popover, which is the evidence the key-binding recorder was live, the
    state the issue says the crash needed.  Confirming the probe really is red on a buggy
    `cosmic-settings` needs an older package, and that is the one thing these probes cannot show on
    a fixed box.
