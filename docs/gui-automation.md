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

- `generate_set_of_mark(image_path, mark_style=..., ...)` - Detect UI elements and annotate them; `mark_style="number"` draws the digit labels the function has always drawn, `mark_style="color"` labels each candidate with a **colour and a shape**, which is the form a vision model can actually read (see "What an id has to look like" below)
- `detect_element_coords(image_path, target_description, llm=None)` - Get coordinates for target; `llm` is a configured LLM client from `harness.llm_client` (defaults to the provider selected in config.json)
- `parse_mark_answer(raw, ids)` / `parse_number_answer(raw)` / `answer_segment(raw)` - read a model reply against the ids that were actually offered, reading only the part of the reply that states the answer

### Locating an unnamed control (`harness.gui.locate`)

The piece the checklist actually needs: COSMIC puts an **icon** on an editable row and no word on the screen
says "edit", so no OCR search can find it.

```python
from harness.gui.locate import locate

where = locate(
    frame, frame_path,
    "the icon that lets this row's text be edited, just to the right of its value",
    region=scan_band,                    # OCR says which row; this is where to look
    verify=my_effect_check,              # the only stop condition
    fallback=[("ink at x=3297-3309", 3303, 327)],   # a proven geometric locator, tried last
    artifacts=artifacts, item_id="system.hostname_changes",
    max_model_calls=2, max_rounds=3,
)
# where == {"aim": [3304, 335], "source": "model", "model_calls": 1, "rounds": [...], ...}
```

It is a loop, not one question, because both halves fail in ways that are measurable at runtime:

| condition | what the loop does |
| --- | --- |
| segmentation offers one candidate and OCR can name its neighbour | aim at it, no model call spent |
| several candidates | mark them with colour+shape ids and ask the model which one is the target |
| **no** candidates | ask the model for the **text next to** the control, then OCR for that text; widen the region for the next round |
| the aim's effect check fails | exclude that aim and ask again without it |
| the endpoint is down or refuses | try the caller's `fallback` points, so a locator gap is reported as a locator gap |

`verify(x, y)` performs the action and reports `(ok, detail)`.  It is the stop condition because a pick is
scored by **the effect of its click near the aim**, never by IoU against a box: measured in
`~/ui_detect_eval` (RESULTS.md #18), two picks that named the wrong id landed 82 px and 27 px away *on the
same control* - a hit for clicking, a miss for IoU.

### Screenshots (`harness.screenshots`)

```python
from harness.screenshots import capture, crop_active_display
```

- `capture(path)` - Take screenshot using configured backend
- `crop_active_display(screenshot, output_path)` - Crop to active display

Screenshot backends are selected based on desktop environment:
- `cosmic-screenshot` for COSMIC
- `gnome-dotool` for GNOME (uses Shift+Print)

#### A freshly installed COSMIC box cannot capture at all (measured 2026-12-24)

Both lab boxes were reinstalled on 2026-12-24 and every capture then failed the same way, with no
indication that the cause was a permission rather than a compositor that draws nothing:

```
$ cosmic-screenshot --interactive=false --notify=false     # after ~30 s
Error taking screenshot: Portal request didn't succeed: Other
$ journalctl --user -b | grep -iE 'access dialog|permission format'
xdg-desktop-portal[2789]: Failed to show access dialog: Timeout was reached
```

The portal core (`xdg-desktop-portal`'s `src/screenshot.c`) reads the permission store's table
`screenshot`, id `screenshot` for the caller's app id, and unless that is a yes it asks an on-screen
`Access` dialog.  Over ssh nobody is at the screen, the dialog call times out, and the request is
denied.  Granting it is a DBus write, and the row persists in `~/.local/share/flatpak/db/screenshot`:

```
busctl --user call org.freedesktop.impl.portal.PermissionStore \
  /org/freedesktop/impl/portal/PermissionStore org.freedesktop.impl.portal.PermissionStore \
  SetPermission sbssas screenshot true screenshot <app-id> 1 <yes-or-YES>
```

The word is what bites: `permissions_to_tristate()` in 1.18.4's `permissions.c` compares against
lowercase `yes`/`no`/`ask`, so a row written as `YES` is dropped with
`Wrong permission format, ignoring (YES)` and the box goes back to timing out, while the 1.21.1 core
on 26.04 accepts `YES`.  Measured on the two boxes: 24.04 (core 1.18.4-1ubuntu2) captures with `yes`,
26.04 (core 1.21.1+ds) with `YES`.  Which app id the core asks about is not readable from the box -
`cosmic-screenshot` never says what it resolves to, and removing any of the three candidate ids was
measured to break capture - so all three are written and the capture itself is the check.
`scripts/grant_screenshot_permission.sh` does exactly that, and `setup.sh` runs it, so a setup that
prints success has a box that can see its own screen.

Two related measurements about the tool: `cosmic-screenshot` has no `--file` option (clap exits with
`unexpected argument '--file' found`), and the output directory is `-s/--save-dir`, only honoured with
`--interactive=false`.  An earlier revision of `scripts/wait_for_session.sh` used `--file` and so
failed its own capture check on every box.

### Dotool (`harness.dotool`)

Input injection:

```python
from harness.dotool import click, mouseto, type_text, key
```

Works on both X11 and Wayland via uinput.

Key names go through `normalize_key` first.  dotool speaks **evdev** names and refuses anything else with
`dotool: WARNING: impossible key for layout: ...` on stderr - which in `dotoold` pipe mode belongs to the
daemon, so the harness never sees the refusal and the step is recorded as if the key had been pressed.
Measured twice: `key escape` does nothing and `key esc` works; `key plus` is rejected even though the string
is in the binary, because `+` is a shift position (`type +` produces it).  So `KEY_ALIASES` maps the names
everyone types out of habit (`escape`, `return`, `ctrl`, `super`) onto the ones that exist, and any name
outside the measured `KNOWN_KEYS` table is printed as a warning rather than passed through quietly.  The
harness's own `key("escape")` was one of those silent no-ops: `edit_row` sent Escape between candidate aims
and nothing reached the compositor.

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

The annotated image shows boxes over detected elements, each carrying an identity: a digit (`mark_style
="number"`) or a colour+shape pair (`mark_style="color"`).

#### What an id has to look like (measured)

This is not cosmetic.  Digit labels are drawn at 0.4 scale, about 10 px tall, which is roughly a third of one
~28 px vision patch: OCR reads such a label back **4 times in 30**, and on three click-proven targets the
digit-labelled arms answered the id 0-1 times out of 3 against a 0.10 chance baseline - they were guessing.
Colour+shape ids scored 3/3 and 4/5 by *effect* in two replications, and the two wrong ones landed on the same
control anyway.  A coarse grid localises well (2/2 against 0.01 chance) but its 160 px cell is the wrong click
point, so nothing here offers cells.  Cost follows the mark: a colour sheet is 47-274 s and 5.4k-23.5k
completion tokens per pick, against 2.8-30.6 s for a numeric one, so colour marks are for the picks where being
right matters.

A shape glyph is only drawn when the shape is part of the id.  Filling a dot into every colour-only mark
invited shape words that named nothing, and the model's answer had to be thrown away (26.04, run
`20261223T170356Z-f55d7c`: ids `red`/`green`/`blue`, reply `green rectangle`, and the green box *was* the
pencil).

### 3. LLM Query

The model is asked which marked element matches a description.  Two rules, both from failures:

* **the target has to be in the question.**  `ask_vlm_for_element` used to send fixed text asking "which
  element is currently selected or highlighted", while `target_description` was stored in the artifact and
  never sent.  A locator that looked available was only ever able to answer one radio-group question.
* **ask for the answer on its own line.**  The prompt ends with `PICK_INSTRUCTION`: one sentence of reasoning,
  then a final `PICK: <colour> [<shape>]` line, and only that line is parsed.  Measured on the About page's
  Device name row (run `20261223T170839Z-575caa`): the model reasoned correctly - "a green square button
  containing a white icon ... consistent with a stylized pencil" - and concluded `green pencil`, but its
  reasoning also mentioned "the red box", and a substring search over the whole reply called that ambiguous.
  Parsing the answer segment turned the same reply into the right click.

```
Which ONE of these boxes is: the icon that lets this row's text be edited?
Reply in two parts: one short sentence of reasoning, then a final line exactly `PICK: <colour>` ...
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
