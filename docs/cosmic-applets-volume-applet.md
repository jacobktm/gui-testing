# Volume applet: two panels, one audio system, two different icons

**Status: not tested here.**  The applet is [`cosmic-applets`](https://github.com/pop-os/cosmic-applets),
which publishes no test checklist, and this harness only turns an observation into a test when a checklist
item can carry it.  Nothing in `tests/cosmic-settings/` covers this.  What follows is the reproduction, the
measurements, and the witness design, so the applet's own framework can start from facts instead of a
re-investigation.

## The observation

On `10.17.90.120` (Pop!_OS 24.04, COSMIC, two enabled outputs), the volume applet drawn in the panel on the
**external** display shows a muted speaker while the one on the **integrated** display shows an unmuted one.
Both panels are showing the state of one audio system, so at most one of them is right.

Raised by a person looking at the desktop on 2026-12-22.  A harness that reads words would never have found
it: the disagreement is an icon, and tesseract does not read icons.

## Environment, as found

```
host      system76@10.17.90.120   Pop!_OS 24.04, COSMIC, cosmic-panel pid stable at 3091 through the probing
frame     3840x1200
outputs   HDMI-A-1  1920x1200 @100% at 0,0        (external, the muted-looking icon)
          eDP-1     1920x1200 @200% at 1920,0     (integrated, the unmuted-looking icon; also carries a
                                                   `US` keyboard-layout indicator the HDMI panel does not)
sinks     pactl list sinks short
            102  alsa_output.pci-0000_80_1f.3.analog-stereo  (default, the built-in speakers)
            121  alsa_output.pci-0000_01_00.1.hdmi-stereo    (HDMI audio)
          pactl get-sink-mute alsa_output.pci-0000_80_1f.3.analog-stereo  ->  Hub Mute: no
```

Session environment for anything that drives the desktop: `XDG_RUNTIME_DIR=/run/user/1000
WAYLAND_DISPLAY=wayland-1 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=COSMIC`.

## Reproduction

1. Enable both outputs at different scales, so each has its own panel:
   `cosmic-randr list` shows connectors, modes, scales and positions.
2. Capture each panel strip separately.  The strip is the top rows **of that output**, using the output's own
   position - the frame's origin is the leftmost enabled output, so on this box eDP-1's panel starts at
   x=1920, not at x=0:

   ```
   cosmic-screenshot --full > frame.png          # one file for the whole layout
   crop HDMI-A-1: x=0    y=0 w=1920 h=64
   crop eDP-1:   x=1920 y=0 w=1920 h=64
   ```
3. Look at the applet at the right-hand end of each strip (a few hundred px in from the output's right edge).
   On this box: HDMI-A-1's speaker has a slash through it, eDP-1's does not.
4. Ask the audio system what it thinks: `pactl list sinks` and `pactl get-sink-mute <sink>` for each sink in
   `pactl list sinks short`.
5. Change the state and watch both strips, one sink at a time:

   ```
   pactl set-sink-mute alsa_output.pci-0000_80_1f.3.analog-stereo 1
   sleep 1.5;  cosmic-screenshot --full          # re-crop both strips, compare pixels
   pactl set-sink-mute alsa_output.pci-0000_80_1f.3.analog-stereo 0
   ```
   then the same for `alsa_output.pci-0000_01_00.1.hdmi-stereo`, and then the *default* sink on its own
   (`pactl set-default-sink …` then mute it), because the applets may be watching the default rather than
   each output's device.

## What was measured, and what it ruled out

| step | result |
|---|---|
| `pactl set-sink-mute <analog-stereo> 1` and back | the sink's own `Mute:` field flipped both times; the top strip of **both** outputs changed by **0 px** |
| still frame against still frame, no changes at all | 0 px, so the 0 px above is not sensor noise |
| `cosmic-panel` pid before and after | unchanged (3091), so the shell did not restart and re-read its config |
| the second sink (`hdmi-stereo`) | present in `pactl list sinks short`, not muted or unmuted during that session, so "each applet tracks its own device" was **not** ruled out |
| the applet's own settings | not opened: the applet's right-click / applet-settings surface was not driven, and the panel's applet configuration lives in `~/.config/cosmic/com.system76.CosmicPanel/v1/` |

So the confirmed part is narrow: on this box, the two panels draw the volume state differently from each
other, and neither redraws when the default sink's mute is changed with `pactl`.

## What stays open

* **Does each applet track a different device?**  With one analog and one HDMI sink, and one panel per
  connector, an applet per output showing its own device would make the disagreement correct behaviour.
  Muting `hdmi-stereo` and re-capturing answers it; that was not done.
* **Is it an update problem or an initial-state problem?**  If an applet renders the right icon at startup
  and then stops listening, muting never moves it (measured) and restarting `cosmic-panel` would fix it -
  not tried, because restarting the shell would disturb everything else on the box.
* **Does the applet watch the default sink, or all sinks?**  Related upstream issue:
  [pop-os/cosmic-applets#340](https://github.com/pop-os/cosmic-applets/issues/340) - the applet keeps
  showing a mute icon after `pactl set-sink-mute @DEFAULT_SINK@ 0`.

## Witness design for the applet's own framework

Everything needed already exists in this harness, so the framework for `cosmic-applets` can start here:

* **state witness**: `pactl list sinks short` to enumerate, `pactl get-sink-mute <sink>` for the truth,
  `pactl set-sink-mute <sink> 0|1` to change it.  Restore every sink's original mute in `finally` - an
  un-muted lab box is how the next test inherits a working box.
* **display witness**: one crop per enabled output, from `cosmic-screenshot --full`, cropped by the output's
  own position and width (`harness.display.randr.cosmic_randr` already returns those), diffed with
  `harness.gui.framediff.changed`.  A threshold of a few tens of px separates a repaint from a still frame
  (measured noise floor 0 px).
* **the claim that survives both explanations**: *each output's volume applet must change when the audio
  state of at least one output device on this machine changes*.  Report the silent outputs by connector
  name, with their pixel deltas and the two crops as artifacts.  Do **not** claim "the icon is wrong" from
  pixels alone - recognising which icon is drawn needs either a template match per icon state, or the model
  path (`harness.vision`), and that is a separate decision.
* **process witness**: `pgrep -x cosmic-panel` before and after, so a redraw caused by a shell restart is
  never read as the applet responding.
* **layout preconditions**: an applet that only exists on some outputs is a capability gap, not a fault, so
  the framework should record `cosmic-randr list` and the applet list per output
  (`~/.config/cosmic/com.system76.CosmicPanel/v1/applets` or equivalent) and skip with that when the
  applet is not present on an output.
* **markers**: same convention as here - `@pytest.mark.destructive` for anything that changes audio state,
  and the marker file's rule that a checklist item maps to one test id.

## Artifacts

The crops this writeup is based on are on `10.17.90.120` under `/tmp/volume/` (`before-HDMI-A-1.png`,
`before-eDP-1.png`).  They were captured by an ad-hoc probe that has since been deleted, so the numbers in
the table above are the durable part; re-running the steps above on that box reproduces them.
