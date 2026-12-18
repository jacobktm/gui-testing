# GUI Automation

This document covers vision-based GUI automation using Set-of-Mark, screenshots, and LLMs.

## Overview

The framework uses a vision-first approach:
1. Capture screenshot of the screen
2. Detect UI elements using OpenCV
3. Annotate elements with numeric labels (Set-of-Mark)
4. Ask a multimodal LLM which label corresponds to the target
5. Convert to screen coordinates and click with dotool

This works across different desktop environments without relying on accessibility APIs.

## Components

### GuiDriver (`harness.gui.driver`)

Main interface for GUI automation:

```python
from harness.gui import GuiDriver

driver = GuiDriver(artifacts=artifacts)
```

**Methods:**
- `go_to(coords)` - Move mouse to normalized coordinates (0-1)
- `click_at(coords)` - Move and click
- `detect_coords_som(target_description, ...)` - Find element coordinates via SoM
- `detect_power_profile_som(os_id, target=None, ...)` - Detect active power profile
- `capture_and_detect(...)` - Full capture and detection flow

### Set-of-Mark (`harness.gui.set_of_mark`)

Implements element detection and annotation:

```python
from harness.gui.set_of_mark import generate_set_of_mark, detect_element_coords
```

- `generate_set_of_mark(image_path)` - Detect UI elements and create annotated image with labels
- `detect_element_coords(image_path, target_description, llm=None)` - Get coordinates for target; `llm` is a configured LLM client from `harness.llm_client` (defaults to the provider selected in config.json)

### Screenshots (`harness.screenshots`)

```python
from harness.screenshots import capture, crop_active_display
```

- `capture(path)` - Take screenshot using configured backend
- `crop_active_display(screenshot, output_path)` - Crop to active display

Screenshot backends are selected based on desktop environment:
- `cosmic-screenshot` for COSMIC
- `gnome-dotool` for GNOME (uses Shift+Print)

### Dotool (`harness.dotool`)

Input injection:

```python
from harness.dotool import click, mouseto, type_text, key
```

Works on both X11 and Wayland via uinput.

### Coordinates (`harness.gui.coords`)

Coordinate handling and scaling:

```python
from harness.gui import Coords
from harness.gui.coords import adjust_coords, get_display_resolution
```

- `Coords` - Predefined coordinates for system76-power UI elements, normalized to
  0-1 of the display they were measured on
- `adjust_coords(coords, src_res, dst_res)` - Scale coordinates between resolutions.
  Same aspect ratio needs no change; right-anchored elements (`x > 0.85`, the tray
  and its menus) keep their pixel offset from the right edge instead of their
  percentage, because a panel menu is anchored to the edge, not to the middle
- `get_display_resolution()` - Panel size as the display server reports it: Wayland
  via `cosmic-randr`, X11 via `xrandr`, then GDK monitors. There is **no fallback
  value**: when all three fail it raises `DisplayGeometryError`, and the workflows
  turn that into a failed item (`display geometry unknown: ...`). Guessing a panel
  size is worse than failing, because the caller would go on clicking a layout
  scaled for a display it never measured

The *source* resolution of a coordinate set comes from the platform flavor,
`flavor.get_coord_source()`. There is deliberately no per-release table of source
resolutions: a release with no dedicated flavor (Pop!_OS 26.04, which ships the
same COSMIC shell as 24.04) inherits the family flavor's answer, rather than
looking unsupported because nobody added a row to a table nothing reads. For the
COSMIC flavors that answer is measured, not declared: panel size divided by the
compositor's scale factor, because COSMIC lays the panel and its menus out in
logical pixels and scales them (`harness.display.wayland.logical_resolution()`).
On the 24.04 machine that is 1920x1200 logical against a 3840x2400 panel, and a
declared 16:9 source there mis-scaled every click - see
[Testing on COSMIC](cosmic-platform.md).

## Locating the session before asking it anything

A run is usually started over ssh, from a timer, or by a systemd resume unit, and
none of those have a desktop session environment: `WAYLAND_DISPLAY`, `DISPLAY` and
`XAUTHORITY` are unset even though a compositor is running and taking input. GDK,
`cosmic-randr`, `cosmic-screenshot` and `xrandr` all resolve the session from that
environment, so before anything asks the display server a question, the harness finds
the session. Both resolvers set variables only when they find something, so on either
desktop one of them is a no-op, and both return `(value, note)` where the note says
how it decided - that note goes into the run manifest.

- **Wayland** (`harness.display.wayland`): takes `WAYLAND_DISPLAY` when that socket
  exists, otherwise the lowest real `wayland-<n>` in `$XDG_RUNTIME_DIR`. The
  conventional name is not always the real one - on the 24.04 machine the socket is
  `wayland-1` - and `wayland-<n>.lock` is a lock file, which fails with the same
  unhelpful `NoCompositor` error as naming nothing. Also parses the compositor's
  scale factor for the coordinate source.
- **X11** (`harness.display.x11`): takes `DISPLAY` when a matching socket exists in
  `/tmp/.X11-unix`, otherwise the lowest one found. It claims a display only when it
  can also find an authority file - `/run/user/<uid>/gdm/Xauthority` before
  `~/.Xauthority`, plus the mutter Xwayland files - because a Wayland machine has an
  X socket too (Xwayland's, inside the compositor), and a socket is not a session:
  with no authority to connect with it returns `(None, reason)` and says the socket
  may be Xwayland's.

If neither finds a session, `get_display_resolution()` raises
`DisplayGeometryError` naming the probes that failed. There is no fallback panel
size, and `scripts/gui_preflight.py` refuses to start a suite in that state: clicks
scaled for a display nobody measured produce failures that look like the desktop's
fault.

## Set-of-Mark Flow

### 1. Element Detection

OpenCV detects UI elements (buttons, clickable regions, etc.) and assigns numeric IDs.

#### What segmentation actually offers (measured)

Those IDs are only useful if the real element is among them, and on a Pop!_OS 22.04
desktop it was not. Measured against two boxes whose clickability was established by
clicking them and seeing the effect in the next screenshot:

| dilation | candidates offered | proven elements among them |
| --- | --- | --- |
| 7x7 kernel, 2 iterations (what this module does) | 66 | **0 of 2** (best IoU 0.0) |
| 7x7, 1 iteration | 831 | 2 of 2 (IoU 0.76, 0.64) |
| 3x3, 1 iteration | 735 | 2 of 2 (**IoU 1.0**) |
| 3x3, 1 iteration, area cap 2000 px | 439 | 2 of 2 (IoU 1.0) |

The chain that produces the zero: the 7x7 dilation run twice welds a window and its
chrome into one outline, `RETR_EXTERNAL` then reports that outline and nothing inside
it, and the `max_ratio < 0.9` filter discards the weld. Chrome is deleted twice, and
`RETR_EXTERNAL` alone is not the culprit - switching to `RETR_LIST`/`RETR_TREE` gives
more boxes (524) and still nothing in the chrome, while halving the dilation with
`RETR_EXTERNAL` untouched goes from 0/2 to 2/2.

`generate_set_of_mark()` now exposes `dilate_kernel`, `dilate_iterations`,
`contour_mode` and `max_area`. The defaults are unchanged, because they are what the
existing suite was written and verified against; changing them is a suite-visible
decision that needs a run against the green 22.04 results, not a guess.

Two related measurements, both from `~/ui_detect_eval` on the test box:

* **density, not font size, is what makes the numbers unreadable.** Sampling 30 marks
  and OCR-ing them back off the annotated frame: 4/30 read back at the harness's 0.4
  font scale (12 px digits) and 4/30 at 1.2 (33 px digits). A control render on a blank
  patch reads correctly at every scale, so the failure is clutter. Cropping first is the
  fix: the top bar alone yields **10** candidates and both proven elements at IoU 1.0; a
  400x40 corner yields 4.
* **the prompt in step 3 below is not the prompt in the code.** The shipped prompt asks
  which element is "currently selected or highlighted" and never mentions the target.

### 2. Annotation

The annotated image shows numbered boxes/labels over detected elements.

### 3. LLM Query

The LLM is asked to identify which numbered element matches the description:

```
Which numbered element in this image is the "Power Mode" dropdown?
Answer with just the number.
```

### 4. Coordinate Extraction

The center of the selected element's bounding box is converted to normalized coordinates (0-1) and returned.

### 5. Proving a click landed (measured on 22.04)

A screenshot can prove a click, but only with the right comparison, and it cannot show
the pointer:

| measurement | result |
| --- | --- |
| two captures with nothing between them | 0 px different - capturing does not perturb the screen |
| top-bar clock, 3 s apart | 114 px |
| a notification banner appearing | **32,004 px**, in `[748,36,424,76]` |
| the mouse cursor, park-then-move captures | absent - 34 px and 20 px differences, no sprite |

So "the screenshot changed" is not an effect check: a banner is 32,000 px, bigger than
some real effects. What works is **a changed region that contains the point the click
was aimed at**. Two clicks verified that way end to end with `dotool` as the only input
tool: aim `[52,17]` → 172,708 px changed, largest box `[4,52,340,1036]` (the overview
opened), changed box at the aim `[3,3,99,26]`; aim `[1866,16]` → 95,049 px changed, menu
panel `[1591,38,323,289]`, changed box at the aim `[1817,3,100,26]`.

Practical form for a test: capture, act, capture with the pointer parked away from the
target, then assert that a changed blob overlaps the aim rectangle. Effect assertions
should name a rectangle, never the whole frame.

## Usage Patterns

### Find and Click an Element

```python
driver = GuiDriver(artifacts=artifacts)
coords = driver.detect_coords_som("the Balanced power profile option")
if coords:
    driver.click_at(coords)
```

### Using UIWorkflow

```python
from harness.workflows import UIWorkflow

ui = UIWorkflow(artifacts=artifacts)
result = ui.detect_from_ui(
    clicks=[(0.1, 0.05), (0.3, 0.2)],  # Open Settings, navigate
    prompt="Which power profile is currently selected? Answer: performance, balanced, or battery",
    expected={"performance", "balanced", "battery"},
    wait_after_clicks=8.0,
)
if result.success:
    print(result.data["value"])
```

### Custom Detection

```python
from harness.gui.set_of_mark import detect_element_coords

# Uses the LLM provider selected in config.json:
coords = detect_element_coords(
    "/tmp/screenshot.png",
    "the Apply button",
)
```

### Evidence: every model input is an artifact

A visual verdict is only as checkable as the image behind it, so every
detection attempt preserves its evidence in the run bundle — including attempts
that failed and runs that end in a disagreement:

```text
items/<item_id>/detect/001-attempt0_full.png      desktop frame as captured
items/<item_id>/detect/002-attempt0_active.png    the crop actually sent
items/<item_id>/detect/003-attempt0.json          prompt, expected set, raw reply,
                                                  parsed value/normalized, error
```

Set-of-Mark paths add `..._som.png` — the numbered sheet the model was shown —
and the detection record also carries `candidates`, every element the detection
stage offered: its ID, bounding box, center and OCR label. When a selection is
made, a `..._pick` record pairs the chosen candidate with the coordinate or
label it produced.

That candidate list is what makes the bundle useful for more than one run. It
separates "the element the test needed was never a candidate" (a contour or
grouping problem in `set_of_mark.py`) from "the model picked the wrong
candidate" (a prompt or vision problem), and across runs it is the corpus for
tuning detection — box sizes, the dilation that groups a checkmark with its
text, the labels drawn on the sheet.

This matters more than it looks: captures are written to a scratch directory,
and a run with reboot tests walks that directory across boots which wipe it.
Before this was fixed, a run could finish with a failed visual check and *no*
record of what the model had been shown, which made the verdict impossible to
review. Scratch is working space, never evidence.

Rules for new code:

- Pass `artifacts=` and `item_id=` to the detection helpers; they preserve
  automatically. Without `item_id` there is nothing to preserve, so a bare
  helper call is fine only for throwaway probing.
- For a custom vision path, call `harness.artifacts.preserve_capture(artifacts,
  item_id, phase, step, full=..., active=..., annotated=..., detection={...})`
  rather than writing your own saves — one mechanism, one artifact shape.
- `preserve_capture` **moves** the images out of scratch, so call it when a
  frame stops being needed as a working file; mid-loop call sites that only
  preserve the desktop frame must not hand it the crop that comes next.
- Preservation never raises. A failed artifact write is logged and the test
  continues, because losing evidence must not change a verdict.

## Configuration

### LLM provider

Configure in `config.json` (`provider` is `ollama` or `strata`; see
`docs/configuration.md` for all keys):
```json
{
  "llm": {
    "provider": "ollama",
    "ollama": {
      "REMOTE_OLLAMA_IP": "192.168.1.100",
      "REMOTE_OLLAMA_PORT": "11434",
      "model": "qwen3-vl:8b"
    }
  }
}
```

### Screenshot Tool

Set in config or auto-detected by `setup.sh`:
```json
{
  "screenshot_tool": "cosmic-screenshot"
}
```

## Tips & Best Practices

1. **Wait after clicks** - UI animations need time; use 2-8 second waits
2. **Crop to active display** - Avoids issues with multiple displays
3. **Retry on failure** - LLM responses can be inconsistent; use retries
4. **Dismiss notifications** - Click center of screen to dismiss screenshot notifications
5. **Use specific descriptions** - "the Balanced radio button" is better than "balanced"
6. **Handle different resolutions** - Use coordinate scaling for predefined coords
7. **Test on target desktop** - SoM behavior can vary slightly between GNOME/COSMIC
8. **Keep prompts simple** - Ask for specific choices, easier to parse

## Troubleshooting

### No elements detected
- Check OpenCV is working
- Ensure screenshot was captured successfully
- Try different element detection parameters

### Wrong element selected
- Make description more specific
- Use clearer prompts
- Check if element is actually visible

### Coordinates off
- Verify display resolution detection
- Check coordinate scaling
- Ensure using correct display

### LLM provider issues
- Verify the configured LLM server (Ollama or Strata) is running and accessible
- Check the model is loaded/pulled and supports vision (multimodal; for Strata a GGUF with mmproj)
- Ensure sufficient GPU memory
- Check network connectivity if remote
