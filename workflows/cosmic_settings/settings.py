"""COSMIC Settings: open it, go to a page, act on one control, and prove the effect out-of-band.

This is the workflow every item in `tests/cosmic-settings/` runs through.  The recipe was proven in
the side project (10/10 sidebar pages witnessed, the power-mode control green in 24.6 s) and is
ported here unchanged in behaviour, with the harness's own artifacts, dotool and capture paths.

The order of evidence is deliberate and reflects what each source is worth:

1. **witness commands** (`system76-power profile`, `timedatectl …`, `wpctl get-volume`,
   `cosmic-randr list`) run before and after - the verdict;
2. **the config diff** of `~/.config/cosmic` and `~/.local/state/cosmic` - how a control's key gets
   found, and the record that some controls (power mode) write **no key at all**;
3. **`active_page`** for navigation - the file COSMIC Settings writes, whose ids are *not* the
   sidebar labels;
4. **the frame diff** - the repaint, recorded so a reviewer can see it, never used as the verdict.

Nothing is cached across calls except within one workflow instance: the Displays items change the
output layout, so the geometry is re-read from `cosmic-randr` before every click.  A cached scale is
what made the first navigation run aim eight clicks at the wrong screen (695 px off, 0 pages
changed).
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Sequence

from harness.cleanup import register_cleanup
from harness.cosmic.rows import content_box, control_aim, crop_box, effect_summary, looks_like_hover
from harness.cosmic.state import (
    CONFIG_ROOT,
    PAGE_IDS,
    STATE_ROOT,
    active_page,
    diff_config,
    run_witness,
    run_witnesses,
    settings_running,
    snapshot_config,
    witness_changes,
)
from harness.config import debug_artifacts
from harness.display.randr import Output, cosmic_randr, frame_size, layout_report, output_at, to_norm
from harness.dotool import (click, drag_and_drop, key, mouseto, send_keys, type_text,
                            wheel)
from harness.gui.driver import scratch_dir
from harness.gui.locate import locate, transcribe_with_model
from harness.gui.framediff import changed
from harness.gui.ocr import (OcrUnavailable, find_phrase, ocr_line, read_words,
                         words_in_region)
from harness.gui.set_of_mark import ask_about_sheet
from harness.gui.slider import read_track
from harness.screenshots import capture
from harness.workflows.base import Workflow, WorkflowResult

__all__ = ["CosmicSettingsWorkflow", "SIDEBAR_LABELS", "pick_band_reading", "CLOCK_TOKEN"]

#: sidebar label as it reads on screen, per page key.  Measured legible by OCR on both COSMIC boxes:
#: `Network & wireless  Bluetooth  Accessibility  Desktop  Displays  Sound  Power & battery
#: Input devices  Applications  Time & language  System & accounts`.
SIDEBAR_LABELS = {
    "network": "Network & wireless",
    "bluetooth": "Bluetooth",
    "accessibility": "Accessibility",
    "desktop": "Desktop",
    "displays": "Displays",
    "sound": "Sound",
    "power": "Power & battery",
    "input": "Input devices",
    "applications": "Applications",
    "time": "Time & language",
    "system": "System & accounts",
}

#: how long to let the desktop settle after each kind of input, measured on the 24.04 box: shorter
#: waits made the launcher drop typed characters and made windows appear after the "opened" frame.
SETTLE = {"launcher": 1.8, "type": 2.2, "enter": 3.2, "click": 1.6, "control": 2.0, "close": 2.0}

#: the lowest tesseract confidence a digit word needs to be believed as a row's printed value.  Measured on
#: 10.17.90.120 (2026-12-25): the Input volume row printed 85 and OCR read `385` - the mic icon (`&` at x 1125)
#: fused onto the number starting at x 1147 - at conf 70.1, while the clean value words on this page sit near
#: 90-97.  Below this, the enlarged crop goes to the model, which read every printed number it was asked about
#: (100, 150, 0); a wrong confident-looking value is worse than an absent one, because it aims presses.
OCR_DIGIT_CONF = 80.0


def _overlaps(a: Sequence[int], b: Sequence[int]) -> bool:
    """Whether two OpenCV boxes `[x, y, w, h]` overlap at all."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw < bx or bx + bw < ax or ay + ah < by or by + bh < ay)


def _crop(frame, box: Sequence[int]):
    """A [x, y, w, h] region of a frame, as OpenCV boxes report them.

    Exists so the same box can be cropped from two captures and compared, which is how a text field's
    own row becomes a witness instead of a guess.
    """
    if frame is None:
        return None
    x, y, width, height = (int(value) for value in box)
    return frame[max(0, y):y + height, max(0, x):x + width]


#: COSMIC's own window shortcuts.  Two sources, and they agree: the panel's Tiling applet popover says
#: `Navigate windows  Super + arrows`, `Move window  Shift + Super + arrows`, `Toggle floating window
#: Super + G`, `Tile current workspace` - and the arrow chords are *navigation*, which the shipped defaults
#: confirm below.  The suite needs two of them: Super+Y for the "Enable tiling" precondition and Super+M for
#: "maximize a window".  Neither is a switch on any Settings page - Desktop -> Window management has nothing
#: to click for tiling, which is how an earlier probe wrongly concluded the precondition was unestablishable.
#: The chords are the compositor's own defaults, read off the file COSMIC's Shortcuts page ships:
#: `/usr/share/cosmic/com.system76.CosmicSettings.Shortcuts/v1/defaults`.  That file is byte-identical on
#: the 24.04 and 26.04 boxes, and neither box has an override under
#: `~/.config/cosmic/com.system76.CosmicSettings.Shortcuts/v1/`, so what it says is what is bound.  The
#: window-management entries it contains:
#:
#:     (modifiers: [Super], key: "y"):    ToggleTiling          line 85
#:     (modifiers: [Super], key: "m"):    Maximize              line 89
#:     (modifiers: [Super], key: "Up"):   Focus(Up)             line 11
#:     (modifiers: [Super], key: "Down"): Focus(Down)           line 12
#:     (modifiers: [Super], key: "g"):    ToggleWindowFloating  line 86
#:
#: **Super+Up and Super+Down are focus movements, not maximize and unmaximize.**  An earlier version of this
#: table sent Super+Up for "maximize a window" (items 12 and 14's precondition) and Super+Down to undo it,
#: which is why the precondition never existed: the press moves focus, the window keeps its size, and on
#: 24.04 the panel strip changed by exactly 0 px across it - a correct measurement of a chord that does
#: nothing to the window.  There is no `Unmaximize` entry in the file, so Super+M is a toggle, and
#: `maximize_window` / `unmaximize_window` each confirm the direction by measuring the window's area.
#:
#: Also worth recording, because the directions are not what the arrow keys suggest: the workspace chords are
#: `(Super, Ctrl)` with `Left`/`Up` -> `PreviousWorkspace` and `Right`/`Down` -> `NextWorkspace` (lines
#: 49-52).  COSMIC's workspaces are one linear list, so Up means previous and Down means next, not
#: "workspace above" and "workspace below".
WINDOW_SHORTCUTS = {"tile_workspace": ("leftmeta", "y"), "maximize": ("leftmeta", "m"),
                    "unmaximize": ("leftmeta", "m"), "toggle_floating": ("leftmeta", "g")}

#: COSMIC's own chords for putting a window on another output, from the same shipped file.  Printed by
#: `probes/window_placement.py` (phase E, 10.17.90.120, probe run `20261226T061428Z-a7e019`):
#:
#:     (modifiers: [Super, Alt],        key: "Left"/"Down"/"Up"/"Right"): SwitchOutput(dir)
#:     (modifiers: [Super, Shift, Alt], key: "Left"/"Down"/"Up"/"Right"): MoveToOutput(dir)
#:     (modifiers: [Super, Shift],      key: "j"/"k"/"l"):               Move(Down/Up/Right)
#:
#: `MoveToOutput` is the one the harness needs, and it is the only lever of its kind available: a **drag cannot
#: move a window between outputs here**, because `drag()` requires both endpoints on one reachable output - a
#: `mouseto` pair is interpreted against a single output, which is the rule the 695 px miss taught.  `SwitchOutput`
#: moves focus rather than the window, so it is not the verb for placement, and `Move(...)` (Super+Shift+arrows)
#: is the panel applet's "Move window", which the probe measured as moving nothing between outputs.
#:
#: Why this matters: on 24.04 which output the settings window sits on decided six items (bundle
#: `20261226T015444Z-ad7887`, window on the scale-1 HDMI panel: sidebar labels unreadable, the Device-name caret
#: never established, display-tile aims refused), and re-launching cannot change it - COSMIC restores the
#: placement, three launches, the same box to the pixel (`20261226T053021Z-9d8523`).
MOVE_TO_OUTPUT_CHORDS = {"Left": ("leftmeta", "leftshift", "leftalt", "left"),
                         "Right": ("leftmeta", "leftshift", "leftalt", "right"),
                         "Up": ("leftmeta", "leftshift", "leftalt", "up"),
                         "Down": ("leftmeta", "leftshift", "leftalt", "down")}

#: how far down the top edge to look for the panel.  A panel that is not found where it is expected is
#: a measurement failure that must be visible, not a test failure: on 10.17.91.235 (26.04, 2026-12-22)
#: the panel clock item failed because a 40 px crop of the strip read `| < | = |` instead of a clock.
#: 40 px is the measured panel height on the 24.04 box; a scaled output draws a taller panel, so a
#: couple of extra heights are tried and the most legible reading wins.
PANEL_BAND_HEIGHTS = (40, 56, 72)

#: what makes one band reading worth believing.  Not "the most characters": on 26.04 the winner was
#: `I ea ae eee` (11 characters) from a scale-1 panel whose 13 px text tesseract cannot segment, and that
#: string then decided two product verdicts (`before-state was not a 12-hour panel clock`).  A clock-shaped
#: token is the shape of what the panel is *for*, so it is what decides which reading to trust; callers get
#: `plausible_clock` and skip on it instead of failing a claim about text they could not read.
CLOCK_TOKEN = re.compile(r"\d{1,2}:\d{2}")


def pick_band_reading(readings: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Which reading of an edge strip to believe, and whether any of them can be believed.

    The rule this replaces was "most characters wins", and on 26.04 it chose noise: a scale-1 panel band OCR'd
    to `I ea ae eee` (11 characters), which beat every shorter reading, and the clock item then failed a
    before-state assertion about text that had never been on screen (bundle `20261226T015320Z-3112d8`; the
    archived crop of that same strip reads `Dec 25, 7:58 PM` when looked at).  Plausibility comes first - a
    reading with a clock-shaped token - and character count only ranks readings that already look like a clock.

    `plausible_clock` is the part a caller has to act on.  When it is false the harness could not read the
    strip, and the item's verdict must be a skip naming that gap: a claim about drawn text needs a reading of
    drawn text.
    """
    if not readings:
        return None
    plausible = [reading for reading in readings if CLOCK_TOKEN.search(reading.get("text") or "")]
    best = dict(max(plausible or readings, key=lambda reading: len(reading.get("text") or "")))
    best["readings"] = readings
    best["plausible_clock"] = bool(plausible)
    if not plausible:
        best["note"] = (
            "no reading of this strip contained a clock-shaped token (tried "
            f"{[(entry.get('output'), entry.get('height'), (entry.get('text') or '')[:24]) for entry in readings]}"
            "); this strip is illegible to the harness, which is a reading gap and not a clock the product is "
            "drawing wrong")
    return best


class CosmicSettingsWorkflow(Workflow):
    """Drives one COSMIC Settings window and records what each step did."""

    def __init__(self, artifacts=None):
        super().__init__(artifacts)
        self.window: list[int] | None = None
        #: where the window currently is, remembered so a step that navigated away by accident can put
        #: the page back - `edit_row` needs this, because typing into the wrong field on this page turns
        #: the content area into search results.
        self.page: str | None = None
        self.subpage: str | None = None
        self.outputs: list[Output] = []
        self.baseline = None
        #: working frames per item, kept in scratch so a failure can be reviewed against them.  Nothing here
        #: reaches the bundle unless it is marked `evidence=True`, the item fails, or debug mode is on.
        self._working: dict[str, list] = {}
        self.frame: tuple[int, int] | None = None
        self._closed = False

    # ------------------------------------------------------------------ plumbing

    def _scratch(self) -> Path:
        """Intermediates only.  Evidence is moved into the run bundle by `_shoot`."""
        root = Path(scratch_dir()) / "cosmic-settings-scratch"
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _shoot(self, item_id: str | None, phase: str, step: str,
               evidence: bool = False):
        """One frame: always to scratch, into the bundle only when it carries a verdict.

        The distinction matters because the alternative was measured: one panel auto-hide item archived **54
        artifacts**, and nearly all of them were crops of the same top strip taken at different moments.  A
        bundle that holds every working frame makes the frames a verdict rests on harder to find, costs
        archive size on runs that reboot the box twenty times, and slows the audit that checks nothing is
        missing.  So:

        * `evidence=True` at the sites where the frame **is** the witness - the strip pair across the switch,
          the window that proves Settings opened, what a model was shown;
        * everything else stays in scratch and is kept only if the test fails, when `flush_working` moves the
          frames that led to the failure into the bundle;
        * `GUI_TESTING_DEBUG_ARTIFACTS=1` (or `"artifacts": {"debug": true}` in config.json) keeps all of it,
          which is what a perception loop needs while it is being tuned.

        Scratch is not evidence: these runs reboot the machine, and `/tmp` does not survive them.
        """
        destination = self._scratch() / f"{item_id or 'noid'}--{step}-{int(time.time() * 1000)}.png"
        try:
            shot = capture(destination)
        except Exception as error:
            print(f"  [cosmic] capture failed at {step}: {type(error).__name__}: {error}", flush=True)
            return None, None
        import cv2

        frame = cv2.imread(str(shot.path))
        if frame is None:
            print(f"  [cosmic] capture unreadable: {shot.path}", flush=True)
            return None, shot
        if self.artifacts is not None and item_id and (evidence or debug_artifacts()):
            from harness.artifacts import preserve_capture

            preserve_capture(self.artifacts, item_id, phase, step, full=shot.path)
        elif item_id:
            # A working frame.  Kept long enough to attach to a failure, and bounded so a long loop cannot
            # fill the scratch directory.
            kept = self._working.setdefault(item_id, [])
            kept.append(shot.path)
            while len(kept) > self.WORKING_FRAMES_KEPT:
                dropped = kept.pop(0)
                try:
                    Path(dropped).unlink()
                except OSError:
                    pass
        return frame, shot

    #: how many working frames per item are kept in scratch for a failure to be reviewed against.  Enough to
    #  see the last few steps; a loop that runs longer is tuned with debug mode on.
    WORKING_FRAMES_KEPT = 10

    def flush_working(self, reason: str, *, item_id: str | None = None,
                      phase: str = "debug") -> int:
        """Move the scratch frames of an item into the bundle, and say how many went.

        Called when a test fails (or when an item's precondition could not be established), so the frames that
        led there are preserved without archiving them for every passing step.
        """
        if self.artifacts is None:
            return 0
        moved = 0
        targets = [item_id] if item_id else list(self._working)
        for key in targets:
            for path in self._working.pop(key, []):
                source = Path(path)
                if not source.is_file():
                    continue
                try:
                    self.artifacts.save_screenshot(key, phase, source, step=f"{reason}-scratch")
                    moved += 1
                except Exception as error:  # noqa: BLE001 - losing an artifact must not change a verdict
                    print(f"  [cosmic] could not preserve {source}: {error}", flush=True)
        if moved:
            print(f"  [cosmic] flushed {moved} working frame(s) into the bundle ({reason})", flush=True)
        return moved

    def _layout(self, item_id: str | None = None, phase: str = "detect") -> list[Output]:
        """Re-read the layout, and refuse to aim at a frame that disagrees with it."""
        self.outputs = cosmic_randr()
        if not self.outputs:
            print("  [cosmic] cosmic-randr returned no outputs: the session environment or the "
                  "parser is wrong, and no click can be converted", flush=True)
        report = layout_report(self.outputs, self.frame)
        if self.artifacts is not None and item_id:
            self.artifacts.save_detection(item_id, phase, report, step="layout")
        return self.outputs

    def _click_frame(self, x: int, y: int, *, note: str = "", settle: float = SETTLE["click"],
                     item_id: str | None = None) -> dict[str, Any]:
        """Click a frame point through the output that contains it, or refuse and say why."""
        if not self.outputs:
            self._layout(item_id)
        norm_x, norm_y, target, reachable = to_norm(self.outputs, int(x), int(y))
        record: dict[str, Any] = {"at": [int(x), int(y)], "note": note,
                                  "output": target.name if target else None,
                                  "reachable": reachable}
        if not reachable:
            # `mouseto` interprets the pair against the focused output.  Sending a pair computed for
            # another output lands the click somewhere unrelated, so refusing is the honest move.
            print(f"  [cosmic] REFUSED click at ({int(x)},{int(y)}): not on output "
                  f"{target.name if target else '?'}", flush=True)
            record["commands"] = None
            return record
        record["norm"] = [round(norm_x, 6), round(norm_y, 6)]
        mouseto((norm_x, norm_y), delay=0.05)
        click("left", delay=0.05)
        time.sleep(settle)
        record["commands"] = [f"mouseto {norm_x:.6f} {norm_y:.6f}", "click left"]
        if self.artifacts is not None and item_id:
            self.artifacts.save_detection(item_id, "action", record, step="aim")
        return record

    # ---------------------------------------------------------------- open/close

    #: How many windows `open_settings` will open looking for one on a usable output.  Three, because the
    #: evidence is one good launch and one bad one and a re-roll costs about twenty seconds each.
    PLACEMENT_ATTEMPTS = 3

    def _readable_output(self) -> Output | None:
        """The enabled output whose text is drawn largest, or None when there is no choice to make.

        Measured on 24.04 with one box and one arrangement (eDP-1 at 0,0 scale 2; HDMI-A-1 at 1920,0 scale 1):

        * bundle `20261225T215842Z-a86baa`, settings window at `[431, 161, 1059, 798]` - on eDP-1 - 31 passed,
          2 skipped, 0 failed;
        * bundle `20261226T015444Z-ad7887`, the same window at `[2353, 131, 1057, 797]` - on HDMI-A-1 - 25
          passed, 6 skipped: the sidebar label `System & accounts` unreadable, the Device name caret never
          established, two display-tile aims and one volume drag never delivered, and no clock preview read on
          the Date & time page.

        Nothing about the product changed between those runs.  The legibility floor is measured: on this same
        release a scale-1 panel's 13 px text OCRs to noise for tesseract at every upscale tried, while the
        scale-2 version of the same surface reads cleanly - and `_click_frame` can only reach a point on the
        output the compositor normalises `mouseto` against, which is why that run's aims were refused before any
        input was sent.  Which output COSMIC opens a new window on is its decision, not the harness's; asking
        again is the honest lever.
        """
        live = [out for out in self.outputs if out.enabled]
        if len(live) < 2:
            return None
        return max(live, key=lambda out: (out.scale, out.logical[0] * out.logical[1]))

    def open_settings(self, *, item_id: str = "cosmic_settings.session") -> WorkflowResult:
        """Launch COSMIC Settings from the launcher and measure the window it produced.

        The window is the region the launch changed - COSMIC gives the harness no window tool, and a
        leftover window makes that region the union of two windows, which corrupted the first
        identity check.  So an existing window is closed first.

        It may launch more than once: the compositor chooses which output a new window lands on, and on a
        two-output box that choice decides whether this harness can read the page at all (see
        `_readable_output`).  Each attempt is recorded, and the accepted window is measured from a capture
        archived as evidence, so a run says which output its clicks were computed against.
        """
        baseline, shot = self._shoot(item_id, "setup", "00-baseline")
        if baseline is None:
            return WorkflowResult(False, item_id, "no baseline frame: cannot drive the desktop")
        self.baseline = baseline
        self.frame = (shot.width, shot.height)

        if settings_running():
            self.close_window()
            baseline, shot = self._shoot(item_id, "setup", "01-clean")
            if baseline is None:
                return WorkflowResult(False, item_id, "no baseline after closing a leftover window")
            self.baseline = baseline
            self.frame = (shot.width, shot.height)

        self._layout(item_id)
        wanted = self._readable_output()
        attempts: list[dict[str, Any]] = []
        typed = None
        restored_placement = False
        for launch in range(1, self.PLACEMENT_ATTEMPTS + 1):
            key("leftmeta")
            time.sleep(SETTLE["launcher"])
            type_text("cosmic settings", delay=0.09)
            time.sleep(SETTLE["type"])
            typed, _ = self._shoot(item_id, "setup", f"02-typed-{launch}")
            key("enter")
            time.sleep(SETTLE["enter"])
            opened, _ = self._shoot(item_id, "setup", f"03-opened-{launch}")
            if opened is None:
                return WorkflowResult(False, item_id, "no frame after launching COSMIC Settings")
            total, boxes = changed(self.baseline, opened)
            self.window = boxes[0] if boxes else None
            landed = None
            if self.window:
                here = output_at(self.outputs, self.window[0] + self.window[2] // 2,
                                 self.window[1] + self.window[3] // 2)
                landed = here.name if here else None
            attempts.append({"launch": launch, "window": self.window, "on": landed,
                             "changed_pixels": total})
            if wanted is None or landed == wanted.name:
                break
            # Measured on 24.04 (bundle `20261226T053021Z-9d8523`), three launches in a row:
            #
            #     launch 1  [2353, 131, 1057, 797]  on HDMI-A-1   197240 px changed
            #     launch 2  [2353, 131, 1057, 797]  on HDMI-A-1   197262 px changed
            #     launch 3  [2353, 131, 1057, 797]  on HDMI-A-1   197401 px changed
            #
            # The window is the same box to the pixel.  COSMIC restores the placement of an app it has opened
            # before, so asking again cannot work: that box is not a roll, it is a memory.  Two identical boxes
            # are therefore the end of this loop, not its midpoint - a third launch costs ~20 s and buys a third
            # copy of the same number.  What could change the placement is a different lever (the state key that
            # stores it, or moving the window), and those are named here rather than attempted blind.
            if len(attempts) >= 2 and attempts[-2]["window"] == attempts[-1]["window"]:
                restored_placement = True
                print(f"  [cosmic] {self.window} on {landed} again, to the pixel: COSMIC restores where it put "
                      f"this window, so re-opening it cannot move it.  Stopping at {launch} launches",
                      flush=True)
                break
            print(f"  [cosmic] the settings window opened on {landed} at {self.window}; {wanted.name} draws "
                  f"the same controls at scale {wanted.scale}, where the text is legible and the clicks are "
                  f"reachable.  Closing and opening again ({launch}/{self.PLACEMENT_ATTEMPTS})", flush=True)
            self._closed = False
            self.close_window()
            time.sleep(SETTLE["close"])

        placed, _ = self._shoot(item_id, "setup", "04-placed", evidence=True)
        total, boxes = (changed(self.baseline, placed) if placed is not None else (0, []))
        self.window = boxes[0] if boxes else self.window
        focused = None
        if self.window:
            center = (self.window[0] + self.window[2] // 2, self.window[1] + self.window[3] // 2)
            focused = output_at(self.outputs, *center)

        # Re-opening cannot move the window (measured: three launches, the same box to the pixel), so the lever
        # is the compositor's own.  Tried only when the window is on an output this harness cannot read well,
        # and judged only by the re-measured box.
        moved = None
        if (wanted is not None and focused is not None and focused.name != wanted.name
                and self.window and self.baseline is not None):
            moved = self.move_window_to_output(wanted, item_id=item_id)
            if moved["reached"] and moved["presses"]:
                final = moved["presses"][-1]
                self.window = final["window"]
                focused = output_at(self.outputs, self.window[0] + self.window[2] // 2,
                                    self.window[1] + self.window[3] // 2)
                total, _boxes = changed(self.baseline, placed) if placed is not None else (total, [])
                print(f"  [cosmic] {len(moved['presses'])} MoveToOutput press(es): the settings window is now "
                      f"{self.window} on {focused.name if focused else None}", flush=True)
            elif not moved["reached"]:
                print(f"  [cosmic] MoveToOutput did not reach {wanted.name}: "
                      f"{[(entry['chord'], entry['window'], entry['on']) for entry in moved['presses']] or moved.get('note')}",
                      flush=True)

        alive = settings_running()
        report = {
            "window": self.window, "changed_pixels": total, "largest_boxes": boxes[:3],
            "frame": list(self.frame) if self.frame else None,
            "layout_frame": list(frame_size(self.outputs)),
            "frame_matches_layout": list(self.frame or ()) == list(frame_size(self.outputs)),
            "focused_assumed": focused.name if focused else None,
            "placement": {"wanted": wanted.name if wanted else None,
                          "wanted_scale": wanted.scale if wanted else None,
                          "landed": focused.name if focused else None,
                          "launches": len(attempts), "attempts": attempts,
                          "compositor_restored_it": restored_placement,
                          "moved_by_chord": bool(moved and moved["reached"] and moved["presses"]),
                          "move": moved},
            "process_alive": alive,
            "note": "the window is what the launch changed; COSMIC publishes no window tool, and "
                    "the focused output is an assumption that click conversion is checked against",
        }
        if self.artifacts is not None:
            self.artifacts.save_detection(item_id, "setup", report, step="window")
        register_cleanup(self.close_window)

        if typed is None:
            report["launcher_frame"] = None
        success = bool(self.window) and alive
        summary = (f"window {self.window} at {report['focused_assumed']}, {total} px changed"
                   if success else f"COSMIC Settings did not open (alive={alive}, boxes={len(boxes)})")
        if success and wanted is not None and moved and moved["reached"] and moved["presses"]:
            summary += (f"; moved to {wanted.name} by COSMIC's MoveToOutput chord "
                        f"({len(moved['presses'])} press(es))")
        if success and wanted is not None and report["focused_assumed"] != wanted.name:
            how = (f"after {len(attempts)} launch(es) and {len(moved['presses'])} MoveToOutput press(es)"
                   if moved else f"after {len(attempts)} launch(es)")
            summary += (f"; not on {wanted.name} (scale {wanted.scale}) {how}: expect rows and labels on "
                        f"{report['focused_assumed']} to be harder to read")
        return WorkflowResult(success, item_id, summary, report)

    def close_window(self) -> None:
        if self._closed or not settings_running():
            self._closed = True
            return
        send_keys(["keydown leftalt", "key f4", "keyup leftalt"])
        time.sleep(SETTLE["close"])
        self._closed = True
        self.window = None

    def close_settings(self, *, item_id: str = "cosmic_settings.session") -> WorkflowResult:
        """Close the window (idempotent) and report how close the desktop is to its baseline."""
        self.close_window()
        after, _ = self._shoot(item_id, "cleanup", "99-closed", evidence=True)
        residual = 0
        if after is not None and self.baseline is not None:
            residual, _ = changed(self.baseline, after)
        gone = not settings_running()
        return WorkflowResult(gone, item_id,
                              f"settings closed={gone}, {residual} px still different from baseline",
                              {"back_to_baseline": residual < 20000, "changed_pixels": residual,
                               "process_alive": not gone})

    def scroll(self, notches: int, *, at: Sequence[int] | None = None,
               item_id: str | None = None) -> dict[str, Any]:
        """Scroll the page under the pointer: negative `notches` scrolls down.

        A wheel event goes to whatever is under the pointer, so the pointer is placed first, through the
        same output conversion a click uses, and the point is refused if it is not on one output - the
        rule is the one that keeps a click on a 2x2 grid from landing on the wrong output.  Default aim is
        the middle of the Settings content area, which is the scrollable part of every page measured so
        far: the sidebar has its own scroll and is not what a caller means.

        Added on 2026-12-24.  Until then the harness could only ever read the part of a page that fit in
        the window, and that gap looked like a product problem: the Panel page's opacity row was reported
        as unreadable while the words that *were* read end `... Gap screen Extend panel edges to`, a row
        cut in half at the bottom edge.
        """
        if not self.outputs:
            self._layout(item_id)
        box = content_box(self.window) if self.window else None
        point = tuple(at) if at else (box[0] + box[2] // 2, box[1] + box[3] // 2)
        norm_x, norm_y, target, reachable = to_norm(self.outputs, int(point[0]), int(point[1]))
        record: dict[str, Any] = {"at": [int(point[0]), int(point[1])], "notches": int(notches),
                                  "output": target.name if target else None,
                                  "reachable": reachable}
        if not reachable:
            print(f"  [cosmic] REFUSED scroll at ({int(point[0])},{int(point[1])}): not on output "
                  f"{target.name if target else '?'}", flush=True)
            record["commands"] = None
            return record
        mouseto((norm_x, norm_y), delay=0.05)
        wheel(int(notches), delay=0.05)
        time.sleep(SETTLE["click"])
        record["commands"] = [f"mouseto {norm_x:.6f} {norm_y:.6f}", f"wheel {int(notches)}"]
        if self.artifacts is not None and item_id:
            self.artifacts.save_detection(item_id, "action", record, step="scroll")
        return record

    def reveal_word(self, word: str, *, item_id: str, max_scrolls: int = 6,
                    notches: int = -3) -> dict[str, Any]:
        """Scroll down until `word` is readable in the page content, and say whether it ever was.

        Whether a control is **below the fold** or **not on this page at all** changes the verdict, and the
        only way to tell them apart is to scroll: the Panel page's opacity row was reported as "could not
        be read" on 10.17.90.120 on 2026-12-24 with the words ending `... Gap screen Extend panel edges
        to` - a row cut in half by the window's bottom edge.

        Each step records the last words it saw, so a `found: False` answer still says what the bottom of
        the page reads.  Scrolling stops at the first read that contains the word, and the page is left
        wherever it stopped; callers that need geometry re-read it afterwards, which `_slider_band` does.
        """
        steps: list[dict[str, Any]] = []
        for attempt in range(max_scrolls + 1):
            frame, _ = self._shoot(item_id, "detect", f"reveal-{attempt}")
            if frame is None or not self.window:
                return {"found": False, "word": word, "steps": steps,
                        "note": "no frame to read the page from"}
            box = content_box(self.window)
            try:
                words = words_in_region(frame, box)
            except OcrUnavailable as error:
                return {"found": False, "word": word, "steps": steps, "note": str(error)}
            if any(self._word_matches(entry.word, word) for entry in words):
                report = {"found": True, "word": word, "scrolls": attempt, "steps": steps}
                if self.artifacts is not None:
                    self.artifacts.save_detection(item_id, "detect", report, step="reveal")
                return report
            steps.append({"scrolls": attempt, "last_words": [entry.word for entry in words][-12:]})
            if attempt < max_scrolls:
                self.scroll(notches, item_id=item_id)
        report = {"found": False, "word": word, "scrolls": max_scrolls, "steps": steps,
                  "note": f"{word!r} was not readable after {max_scrolls} scrolls down"}
        if self.artifacts is not None:
            self.artifacts.save_detection(item_id, "detect", report, step="reveal")
        return report

    # ---------------------------------------------------------------- navigation

    def go_to_page(self, page: str, *, item_id: str | None = None) -> WorkflowResult:
        """Navigate by the sidebar word, and witness the page id the daemon stores.

        No vision model is used here on purpose: the sidebar labels OCR cleanly, a word is a precise
        address, and a checklist has to be reproducible.  Where the word is not readable, the step
        says so and sends no input.
        """
        item_id = item_id or f"cosmic_settings.page.{page}"
        label = SIDEBAR_LABELS.get(page, page)
        expected = PAGE_IDS.get(page, page)
        if not self.window:
            opened = self.open_settings(item_id=item_id)
            if not opened.success:
                return opened
        frame, _ = self._shoot(item_id, "setup", f"page-before-{page}")
        if frame is None:
            return WorkflowResult(False, item_id, "no frame to read the sidebar from")

        x, y, width, height = self.window
        sidebar = [x, y, int(width * 0.24), height]
        try:
            found = words_in_region(frame, sidebar)
        except OcrUnavailable as error:
            return WorkflowResult(False, item_id, str(error))
        lines = find_phrase(found, label, region=sidebar)
        if not lines:
            report = {"page": page, "label": label, "located": False,
                      "words_in_sidebar": [item.word for item in found][:40],
                      "note": "the sidebar label was not readable; nothing was clicked"}
            if self.artifacts is not None:
                self.artifacts.save_detection(item_id, "detect", report, step="navigate")
            return WorkflowResult(False, item_id, f"sidebar label {label!r} not readable", report)

        box = lines[0]["first"].box
        aim = control_aim(box)
        clicked = self._click_frame(*aim, note=f"sidebar row {label!r}", item_id=item_id)
        after, _ = self._shoot(item_id, "verify", f"page-{page}")
        page_id = active_page()
        pixels = changed(frame, after)[0] if after is not None else 0
        report = {"page": page, "label": label, "located": True, "ocr_line": lines[0]["line_words"],
                  "box": list(box), "aim": list(aim), "click": clicked,
                  "active_page": page_id, "expected_id": expected,
                  "witness_matches": page_id == expected, "changed_pixels": pixels}
        if self.artifacts is not None:
            self.artifacts.save_detection(item_id, "verify", report, step="navigate")
        if report["witness_matches"]:
            self.page = page
            self.subpage = None
        return WorkflowResult(bool(report["witness_matches"]), item_id,
                              f"active_page={page_id!r} expected {expected!r}, {pixels} px changed",
                              report)

    # ------------------------------------------------------------------- acting

    def act(self, control: str, *, item_id: str, witnesses: Sequence[str] = (),
            revert: str | None = None, group: Sequence[str] = (),
            config_roots: Sequence[Path] = (CONFIG_ROOT,),
            below: str | None = None) -> WorkflowResult:
        """Change one named control and record what the system says before and after.

        `success` means a witness moved or a config key was written.  A frame that looks different is
        never sufficient: the click can land on a heading (116 px hover, no state) and still change
        pixels.

        `below` disambiguates a label the page draws **more than once**.  Measured on 2026-12-25, the Sound page
        draws `Amplification` at y 440 (the output section) and at y 648 (the input one), each writing its own key,
        and `find_phrase` orders its candidates by how well the line supports the label - which is equally well for
        both, so the one it happened to return first was the lower row and the test wrote the wrong device's key.
        Asking for `Amplification` with `below="Output volume"` means "the one under that heading", which is what
        a person reading the page would say, and the choice is recorded in the report and confirmed afterwards by
        which key moved.
        """
        if not self.window:
            opened = self.open_settings(item_id=item_id)
            if not opened.success:
                return opened

        before_config = {root: snapshot_config(root) for root in config_roots}
        before_witnesses = run_witnesses(witnesses)
        if self.artifacts is not None:
            self.artifacts.save_detection(item_id, "verify",
                                          {"config_files": {str(root): len(state) for root, state
                                                            in before_config.items()},
                                           "witnesses": before_witnesses,
                                           "note": "the system's own answers, before any input"},
                                          step="before")

        frame, _ = self._shoot(item_id, "setup", "control-before")
        if frame is None:
            return WorkflowResult(False, item_id, "no frame to read the control from")
        box = content_box(self.window)
        try:
            region = words_in_region(frame, box)
        except OcrUnavailable as error:
            return WorkflowResult(False, item_id, str(error))
        line = find_phrase(region, control, region=box)
        if not line:
            report = {"control": control, "located": False, "words_in_content": len(region),
                      "sample": " ".join(item.word for item in region[:60]),
                      "candidates": [{"line": cand["line"], "missing": cand["missing"]}
                                     for cand in find_phrase_candidates(region, control, box)],
                      "note": "the control was not readable on one line; nothing was clicked"}
            if self.artifacts is not None:
                self.artifacts.save_detection(item_id, "detect", report, step="control")
            return WorkflowResult(False, item_id, f"control {control!r} not readable", report)

        aim = control_aim(line[0]["first"].box)
        chosen_note = None
        if below:
            # The anchor is found as a **phrase**, exactly the way the control itself is.  Matching only its last
            # word looked reasonable and is provably wrong on the measured page: with `below="Input volume"`,
            # last-word matching finds `volume` first inside `Output volume` at y 291 - above **both**
            # `Amplification` rows - and would then pick y 440, the sink's row, for the source switch.  A
            # candidate line carrying the whole anchor phrase is the row the anchor names, and the choice among
            # the control's candidates is "the nearest one under it".
            anchor = find_phrase(region, below, region=box)
            if not anchor:
                return WorkflowResult(False, item_id,
                                      f"{below!r}, which was to disambiguate {control!r}, was not readable as a "
                                      f"phrase on this page - candidates for the control were at "
                                      f"{[entry['first'].box[1] for entry in line]} and nothing was clicked")
            anchor_y = min(entry["first"].box[1] for entry in anchor)
            under = [entry for entry in line if entry["first"].box[1] > anchor_y]
            if not under:
                return WorkflowResult(False, item_id,
                                      f"no candidate line for {control!r} sits below {below!r} at y {anchor_y} "
                                      f"(candidates at {[entry['first'].box[1] for entry in line]})")
            chosen = min(under, key=lambda entry: entry["first"].box[1])
            chosen_note = (f"{len(line)} lines carry {control!r} "
                           f"({[entry['first'].box[1] for entry in line]}); the one below {below!r} at y "
                           f"{anchor_y} is the line at y {chosen['first'].box[1]}")
            line = [chosen] + [entry for entry in line if entry is not chosen]
            aim = control_aim(chosen["first"].box)
        group_boxes = []
        for sibling in group:
            found = find_phrase(region, sibling, region=box)
            if found:
                group_boxes.append((sibling, found[0]["first"].box))
        clicked = self._click_frame(*aim, note=f"control {control!r}",
                                    settle=SETTLE["control"], item_id=item_id)
        after, _ = self._shoot(item_id, "verify", "control-after")

        after_config = {root: snapshot_config(root) for root in config_roots}
        after_witnesses = run_witnesses(witnesses)
        diffs = {str(root): diff_config(before_config[root], after_config[root])
                 for root in config_roots}
        witness_result = witness_changes(before_witnesses, after_witnesses)
        effect = (effect_summary(frame, after, aim, group_boxes)
                  if after is not None else {"changed_pixels": 0, "boxes": [],
                                             "changed_at_aim": False,
                                             "changed_at_other_control": []})
        wrote_config = any(diff["appeared"] or diff["changed"] for diff in diffs.values())
        hover = looks_like_hover(effect)
        report = {"control": control, "located": True,
                  "ocr_line": line[0]["line_words"],
                  "candidates_y": [entry["first"].box[1] for entry in line],
                  "below": below, "choice": chosen_note,
                  "box": list(line[0]["first"].box), "aim": list(aim), "click": clicked,
                  "effect": effect, "hover_only": hover,
                  "config_diff": diffs, "witnesses_before": before_witnesses,
                  "witnesses_after": after_witnesses, "witness_changes": witness_result,
                  "note": "for radio groups the repaint is at the control that was *previously* "
                          "selected, so changed_at_aim False is not a missed click - the witnesses "
                          "are the verdict"}

        if revert and (witness_result["any"] or wrote_config):
            back = self.act(revert, item_id=f"{item_id}.revert", witnesses=witnesses,
                            config_roots=config_roots)
            report["revert"] = {"control": revert, "success": back.success,
                                "summary": back.summary}
        elif revert:
            report["revert"] = {"control": revert, "skipped": True,
                                "note": "nothing changed, so nothing to restore"}

        if self.artifacts is not None:
            self.artifacts.save_detection(item_id, "verify", report, step="after")

        success = bool(witness_result["any"]) or wrote_config
        summary = (f"{control!r}: witnesses moved {len(witness_result['moved'])}, "
                   f"config keys {sum(len(d['appeared']) + len(d['changed']) for d in diffs.values())}"
                   + (" (hover only)" if hover else ""))
        return WorkflowResult(success, item_id, summary, report)

    def content_words(self, *, item_id: str | None = None,
                      phase: str = "verify") -> dict[str, Any]:
        """The words on the page content right now, plus the frame they came from.

        This is the witness for the items whose effect is a preview rather than system state - the
        Time & language items assert that the Settings preview itself changes format, and nothing
        outside the window changes at all.
        """
        frame, _ = self._shoot(item_id, phase, "content")
        if frame is None or not self.window:
            return {"words": [], "text": "", "note": "no frame or no window"}
        box = content_box(self.window)
        try:
            found = words_in_region(frame, box)
        except OcrUnavailable as error:
            return {"words": [], "text": "", "note": str(error)}
        record = {"words": [item.word for item in found],
                  "text": " ".join(item.word for item in found), "box": box}
        if self.artifacts is not None and item_id:
            self.artifacts.save_detection(item_id, phase, {"text": record["text"][:400],
                                                           "words": len(record["words"])},
                                          step="content")
        return record

    # ------------------------------------------------------------------ sub-pages

    def open_subpage(self, label: str, *, item_id: str, attempts: int = 2) -> WorkflowResult:
        """Open a row inside the page content (Desktop > Panel, Sound > a device, Time > a section).

        There is no `active_page` id for most sub-pages - the file stores the top-level page - so the
        witness is the content itself: the words on screen after the click must differ from the words
        before it.  A click that produces only a hover highlight (under ~200 px) is reported as not
        having opened anything, which is how the heading-vs-row mistake surfaces.

        The click is re-read and repeated once by default, because a first click that changes nothing is
        measured behaviour rather than a missing row: on 10.17.90.120 on 2026-12-24
        `open_subpage("Date & time")` reported `'Date & time': 0 px, 0 new words` in the run at 21:03
        although the row had been read and aimed at, while the run a minute earlier opened that same card
        with `17 022 px, 25 new words`.  Each attempt re-reads the page rather than reusing the old aim, so
        a row that has moved is aimed at where it now is.
        """
        if not self.window:
            opened = self.open_settings(item_id=item_id)
            if not opened.success:
                return opened
        slug = label.lower().replace(" ", "-")
        last: WorkflowResult | None = None
        for attempt in range(max(1, attempts)):
            last = self._open_subpage_once(label, slug=slug, item_id=item_id, attempt=attempt)
            if last.success:
                return last
        return last

    def _open_subpage_once(self, label: str, *, slug: str, item_id: str,
                           attempt: int = 0) -> WorkflowResult:
        """One read-aim-click-witness pass at a content row.  See `open_subpage`."""
        frame, _ = self._shoot(item_id, "setup", f"subpage-before-{slug}-{attempt}")
        if frame is None:
            return WorkflowResult(False, item_id, "no frame to read the row from")
        box = content_box(self.window)
        try:
            before_words = words_in_region(frame, box)
        except OcrUnavailable as error:
            return WorkflowResult(False, item_id, str(error))
        line = find_phrase(before_words, label, region=box)
        if not line:
            report = {"label": label, "located": False, "attempt": attempt,
                      "sample": " ".join(item.word for item in before_words[:60]),
                      "note": "the row was not readable; nothing was clicked"}
            if self.artifacts is not None:
                self.artifacts.save_detection(item_id, "detect", report, step="subpage")
            return WorkflowResult(False, item_id, f"row {label!r} not readable", report)
        aim = control_aim(line[0]["first"].box)
        clicked = self._click_frame(*aim, note=f"sub-page row {label!r}", item_id=item_id)
        after, _ = self._shoot(item_id, "verify", f"subpage-{slug}-{attempt}")
        if after is None:
            return WorkflowResult(False, item_id, "no frame after clicking the row")
        effect = effect_summary(frame, after, aim)
        try:
            after_words = words_in_region(after, box)
        except OcrUnavailable:
            after_words = []
        before_set = {item.word.lower() for item in before_words}
        after_set = {item.word.lower() for item in after_words}
        new_words = sorted(after_set - before_set)
        report = {"label": label, "located": True, "attempt": attempt,
                  "ocr_line": line[0]["line_words"], "aim": list(aim),
                  "click": clicked, "effect": effect, "hover_only": looks_like_hover(effect),
                  "words_before": len(before_set), "words_after": len(after_set),
                  "new_words": new_words[:40], "active_page": active_page(),
                  "note": "the content change is the witness: active_page stores only the top-level "
                          "page for most sub-pages"}
        if self.artifacts is not None:
            self.artifacts.save_detection(item_id, "verify", report, step="subpage")
        opened_content = bool(new_words) and not looks_like_hover(effect)
        return WorkflowResult(opened_content, item_id,
                              f"{label!r}: {effect['changed_pixels']} px, {len(new_words)} new words",
                              report)

    # ---------------------------------------------------------------- window geometry
    #: How the front window's box is measured, in two stages, and everything the scan saw goes into the
    #: report.  EDGE_TOLERANCE is the channel difference treated as an edge, MIN_EDGE_FRACTION how much of
    #: the probe band that edge has to run for, and EDGE_BAND_ROWS the rows used for the vertical scan -
    #: a band that starts below the panel and ends above the bottom edge, so neither edge of the frame can
    #: be mistaken for a side of the window.
    EDGE_TOLERANCE = 24
    #: how much of the probe band a straight edge has to run for, so wallpaper texture and text cannot be
    #: read as the side of a window
    MIN_EDGE_FRACTION = 0.75
    #: the rows the vertical edge scan probes: below the panel, above the bottom edge, so neither edge of
    #: the frame is mistaken for a side of the window
    EDGE_BAND_ROWS = (120, 900)
    #: a column or row counts as part of a window's body when at least this much of it differs from the
    #: desktop captured before the window was opened.  A repaint is not a body: the panel clock changing one
    #: digit makes a handful of columns differ almost completely, and the bounding box of every changed
    #: pixel then reported a whole-output window (`[1925, 9, 1910, 1180]` on a 1920x1200 output, for a
    #: window its own border put at `[2365, 77, 1032, 852]`).
    DENSE_FRACTION = 0.4
    #: a window this wide relative to its output is tiled.  Measured: 1911/1920 px on 24.04 and
    #: 1706/1707 on 26.04 when tiled, 1032 px when floating - the two states are far apart, which is what
    #: makes one fraction safe
    TILED_WIDTH_FRACTION = 0.9
    #: how long to wait before re-reading a window that could not be measured, for the cases where
    #: the read lands while the window is still moving
    WINDOW_SETTLE_S = 1.5
    #: how close to an edge of the frame a window has to reach for `covers_top` / `covers_bottom` to be
    #: true.  Measured on both COSMIC boxes: with auto-hide set to `Never` a tiled window stops at y=38
    #: (24.04) or y=39 (26.04) - the panel's exclusive zone - so "reaches the panel" means reaching row 0,
    #: not merely coming near it, and a handful of pixels of tolerance is for the window's shadow.
    PANEL_ZONE = 8

    def window_geometry(self, *, item_id: str | None = None, phase: str = "verify",
                        band_rows: Sequence[int] | None = None) -> dict[str, Any]:
        """Where the front window is.  COSMIC gives the harness no window list, so this is measured.

        Two measurements, in order of trustworthiness, because each one failed in a way the other did not.
        Both were run on 10.17.90.120 (24.04) and 10.17.91.235 (26.04) on 2026-12-22:

        1. **the window's own border.**  A floating window is read accurately this way: `[2365, 77, 1032,
           852]` on 24.04 and `[2898, 129, 1032, 940]` on 26.04, matching the visible window.  It fails for
           a tiled or maximized window, which has no visible side inside its own output - that scan
           reported **no window at all** for one.
        2. **the region dense against the desktop captured before Settings opened**, measured per output.
           The first version took the bounding box of *every* changed pixel and returned a whole-output box,
           because the panel clock repaints: one changed digit at the top and one at the bottom span the
           screen.  So only columns and rows where most pixels differ count, which is a window's body.

        `covers_top` / `covers_bottom` answer what items 11-16 actually ask: does this window reach the
        strip the panel or dock is drawn on.  Which measurement answered is recorded as `method`; numbers
        from different methods should not be compared without reading it.
        """
        frame, _ = self._shoot(item_id, phase, "geometry-scan")
        if frame is None:
            return {"window": None, "area": 0, "note": "no frame"}

        scanned = self._border_geometry(frame, item_id=item_id, phase=phase, band_rows=band_rows)
        if scanned.get("window"):
            return scanned
        diffed = self._dense_diff_geometry(frame, item_id=item_id, phase=phase)
        if diffed.get("window"):
            return diffed
        height, width = frame.shape[:2]
        return {"window": None, "area": 0, "frame": [width, height], "border_scan": scanned.get("scan"),
                "diff_scan": diffed.get("outputs"),
                "note": "neither the window's border nor a region dense against the desktop baseline was "
                        "found: the desktop has no window, or its content matches the wallpaper"}

    def _border_geometry(self, frame, *, item_id: str | None, phase: str,
                         band_rows: Sequence[int]) -> dict[str, Any]:
        """The window as a rectangle of straight edges, scanned inside each output separately."""
        import cv2
        import numpy as np

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        height, width = gray.shape[:2]
        rows = band_rows if band_rows is not None else self.EDGE_BAND_ROWS
        y0, y1 = max(1, int(rows[0])), min(height - 1, int(rows[1]))
        if y1 - y0 < 200:
            return {"window": None, "area": 0,
                    "note": f"probe band {y0}..{y1} too short in a {width}x{height} frame"}
        if not self.outputs:
            self._layout(item_id)
        origin_x = min((out.position[0] for out in self.outputs if out.enabled), default=0)
        band = gray[y0:y1, :]

        def strong_columns(x0: int, x1: int) -> list[int]:
            """Columns in this output with a sharp vertical edge running most of the band's height."""
            left, right = max(3, x0), min(width - 3, x1)
            if right - left < 100:
                return []
            strip = band[:, left:right]
            moved = np.abs(strip[:, 3:].astype(np.int16) - strip[:, :-3].astype(np.int16))
            need = int(self.MIN_EDGE_FRACTION * strip.shape[0])
            edges = (moved > self.EDGE_TOLERANCE).sum(axis=0) >= need
            return [int(left + x + 3) for x in np.flatnonzero(edges)]

        def strong_rows(x0: int, x1: int) -> list[int]:
            """Rows with a sharp horizontal edge at all three columns probed inside the box."""
            vote = np.zeros(height, dtype=int)
            for column in (x0 + 8, (x0 + x1) // 2, x1 - 8):
                line = gray[:, column]
                moved = np.abs(line[3:].astype(np.int16) - line[:-3].astype(np.int16)) > self.EDGE_TOLERANCE
                vote[3:] += moved.astype(int)
            return [int(y) for y in np.flatnonzero(vote >= 2)]

        whole = strong_columns(0, width)
        scan = {"columns": whole[:6] + whole[-6:], "n_columns": len(whole), "band_rows": [y0, y1],
                "frame": [width, height], "tolerance": self.EDGE_TOLERANCE}
        if len(whole) >= 2 and whole[-1] - whole[0] >= 200:
            left, right = whole[0], whole[-1]
            edges = strong_rows(left, right)
            scan["rows"] = edges[:6] + edges[-6:]
            if len(edges) >= 2 and edges[-1] - edges[0] >= 200:
                box = [left, edges[0], right - left, edges[-1] - edges[0]]
                self.window = box
                report = {"window": box, "area": box[2] * box[3], "method": "border",
                          "on_output": self._output_under(box[0], edges[0]),
                          "covers_top": box[1] <= self.PANEL_ZONE,
                          "covers_bottom": box[1] + box[3] >= height - self.PANEL_ZONE, "scan": scan}
                if self.artifacts is not None and item_id:
                    self.artifacts.save_detection(item_id, phase, report, step="geometry")
                return report
        return {"window": None, "area": 0, "scan": scan, "note": "no bordered window in this frame"}

    def _dense_diff_geometry(self, frame, *, item_id: str | None, phase: str) -> dict[str, Any]:
        """The window as the region dense against the desktop captured before it was opened."""
        import numpy as np

        if self.baseline is None:
            return {"window": None, "area": 0,
                    "note": "no desktop baseline: open_settings captures it, and it is only valid while "
                            "this is the only window on the desktop"}
        if not self.outputs:
            self._layout(item_id)
        height, width = frame.shape[:2]
        origin_x = min((out.position[0] for out in self.outputs if out.enabled), default=0)
        origin_y = min((out.position[1] for out in self.outputs if out.enabled), default=0)
        best, examined = None, []
        for output in self.outputs:
            if not output.enabled:
                continue
            x0 = max(0, output.position[0] - origin_x)
            y0 = max(0, output.position[1] - origin_y)
            x1, y1 = min(width, x0 + output.logical[0]), min(height, y0 + output.logical[1])
            if x1 - x0 < 100 or y1 - y0 < 100:
                continue
            here, there = frame[y0:y1, x0:x1], self.baseline[y0:y1, x0:x1]
            if here.shape != there.shape:
                examined.append({"output": output.name, "note": "baseline does not cover this output"})
                continue
            mask = np.abs(here.astype(np.int16) - there.astype(np.int16)).max(axis=2) > self.EDGE_TOLERANCE
            columns = np.flatnonzero(mask.mean(axis=0) >= self.DENSE_FRACTION)
            rows = np.flatnonzero(mask.mean(axis=1) >= self.DENSE_FRACTION)
            examined.append({"output": output.name, "changed_pixels": int(mask.sum()),
                             "fraction": round(float(mask.mean()), 4),
                             "dense_columns": int(columns.size), "dense_rows": int(rows.size)})
            if (columns.size == 0 or rows.size == 0 or columns[-1] - columns[0] < 200
                    or rows[-1] - rows[0] < 200):
                continue
            box = [x0 + int(columns[0]), y0 + int(rows[0]),
                   int(columns[-1] - columns[0]) + 1, int(rows[-1] - rows[0]) + 1]
            if best is None or box[2] * box[3] > best["box"][2] * best["box"][3]:
                best = {"box": box, "output": output.name}
        if best is None:
            return {"window": None, "area": 0, "outputs": examined,
                    "note": f"no output has a region dense enough ({self.DENSE_FRACTION} of its columns and "
                            "rows changed against the desktop baseline) to be a window"}
        box = best["box"]
        self.window = box
        report = {"window": box, "area": box[2] * box[3], "method": "baseline-diff",
                  "on_output": best["output"], "frame": [width, height],
                  "covers_top": box[1] <= self.PANEL_ZONE,
                  "covers_bottom": box[1] + box[3] >= height - self.PANEL_ZONE, "outputs": examined}
        if self.artifacts is not None and item_id:
            self.artifacts.save_detection(item_id, phase, report, step="geometry")
        return report

    def chord(self, name: str, *, item_id: str, settle: float = 1.6,
              config_roots: Sequence[Path] = (CONFIG_ROOT, STATE_ROOT)) -> dict[str, Any]:
        """Send one known COSMIC window shortcut and record what it did to the window and the config.

        The shortcut goes to the compositor, not to a widget, so it needs no geometry to send - which
        is the point: tiling and maximizing are the checklist's preconditions, and they are not
        reachable by clicking a labelled control anywhere in Settings.
        """
        if name not in WINDOW_SHORTCUTS:
            return {"ok": False, "chord": name, "note": f"unknown chord {name!r}",
                    "known": sorted(WINDOW_SHORTCUTS)}
        modifier, key_name = WINDOW_SHORTCUTS[name]
        before_config = {root: snapshot_config(root) for root in config_roots}
        before = self.window_geometry(item_id=item_id, phase="setup")
        send_keys(f"keydown {modifier}\nkey {key_name}\nkeyup {modifier}")
        time.sleep(settle)
        after = self.window_geometry(item_id=item_id, phase="verify")
        diffs = {str(root): diff_config(before_config[root], snapshot_config(root))
                 for root in config_roots}
        grew = after.get("area", 0) > before.get("area", 0)
        shrank = after.get("area", 0) < before.get("area", 0)
        report = {"chord": name, "keys": [modifier, key_name], "ok": True,
                  "geometry_before": before, "geometry_after": after,
                  "geometry_grew": grew, "geometry_shrank": shrank,
                  "covers_top_after": after.get("covers_top"),
                  "covers_bottom_after": after.get("covers_bottom"),
                  "config_diff": diffs,
                  "keys_touched": [key for diff in diffs.values()
                                   for key in diff["appeared"] + diff["changed"] + diff["gone"]]}
        if self.artifacts is not None:
            self.artifacts.save_detection(item_id, "verify", report, step="chord")
        return report

    def set_tiling(self, want: bool, *, item_id: str, tries: int = 3) -> WorkflowResult:
        """Put the session's tiling into a known state, and report the state that was measured.

        Tiling has no config key and no Settings switch: **Super+Y** toggles it, and the toggle is
        session-wide, so a test that inherits a tiled session from the test before it can press the shortcut
        and see nothing move.  Measured on 10.17.90.120 (24.04), that is exactly what happened in a chained
        run: `Super+Y: window [1925, 6, 1911, 1190] -> [1925, 6, 1911, 1190]`, which reads as "the shortcut
        does nothing" and actually means "it was already on".

        So the state is read rather than assumed.  A window counts as **tiled** when its box covers at least
        `TILED_WIDTH_FRACTION` of its output's width: measured, the tiled window was 1911 of 1920 px wide on
        24.04 and 1706 of 1707 on 26.04, while a floating window of the same app was 1032 px - nothing sits
        near the line, which is what makes a single fraction safe here.
        """
        if not self.outputs:
            self._layout(item_id)
        history = []
        for attempt in range(tries):
            geometry = self.window_geometry(item_id=item_id, phase="verify")
            tiled, evidence = self._looks_tiled(geometry)
            if tiled is None:
                # A measurement taken while the window is still being re-laid out finds neither its border
                # nor a dense region: both boxes' runs reported `cannot tell whether the window is tiled:
                # None` on the first read of a test and then measured `[2365, 77, 1032, 852]` /
                # `[2898, 131, 1032, 938]` a moment later in the same test.  So read once more before
                # calling the state unknowable.
                time.sleep(self.WINDOW_SETTLE_S)
                geometry = self.window_geometry(item_id=item_id, phase="verify")
                tiled, evidence = self._looks_tiled(geometry)
            history.append({"attempt": attempt, "tiled": tiled, "window": geometry.get("window"),
                            "method": geometry.get("method"), **evidence})
            if tiled is None:
                return WorkflowResult(False, item_id,
                                      f"cannot tell whether the window is tiled: {geometry.get('note')}",
                                      {"history": history, "tiled": None})
            if tiled == want:
                return WorkflowResult(True, item_id,
                                      f"tiling is {'on' if want else 'off'} (window "
                                      f"{geometry.get('window')}, {evidence['width_fraction']} of the "
                                      f"output's width) after {attempt} presses",
                                      {"history": history, "tiled": tiled, "wanted": want})
            press = self.toggle_tiling(item_id=f"{item_id}.press-{attempt}")
            history[-1]["press"] = press.summary
        geometry = self.window_geometry(item_id=item_id, phase="verify")
        tiled, evidence = self._looks_tiled(geometry)
        history.append({"final": True, "tiled": tiled, "window": geometry.get("window"), **evidence})
        return WorkflowResult(tiled == want, item_id,
                              f"tiling could not be set to {'on' if want else 'off'}; the window ended as "
                              f"{geometry.get('window')}, {evidence.get('width_fraction')} of the output's "
                              f"width", {"history": history, "tiled": tiled, "wanted": want})

    def _output_under(self, x: int, y: int) -> str | None:
        """Which enabled output this point lies on, in frame coordinates."""
        if not self.outputs:
            return None
        origin_x = min((out.position[0] for out in self.outputs if out.enabled), default=0)
        origin_y = min((out.position[1] for out in self.outputs if out.enabled), default=0)
        for output in self.outputs:
            if not output.enabled:
                continue
            left, top = output.position[0] - origin_x, output.position[1] - origin_y
            if left <= x < left + output.logical[0] and top <= y < top + output.logical[1]:
                return output.name
        return None

    def window_output(self, *, item_id: str | None = None) -> str | None:
        """Which output the window currently sits on, in that output's own name.

        An auto-hide claim is about one surface: the window, the overlap, and the strip that has to move all
        have to be on the same output.  On 10.17.90.120 (24.04) they were not - the window was tiled at
        `[1925, 38, 1911, 1090]`, which is eDP-1, while the strip witness was cropped from the first enabled
        output, HDMI-A-1, and the switch's effect measured 0 px on a dock the window never touched.  Callers
        take this once, before they change the window's state, and pass it to `panel_snapshot` /
        `dock_snapshot` / `panel_band`.

        A maximized window has no measurable border, so this is read **before** maximizing; after it, the
        remembered value is still the right one, because maximizing does not move a window between outputs.
        """
        if not self.window:
            self.window_geometry(item_id=item_id or "cosmic_settings.window_output", phase="setup")
        return self._output_of_window()

    def _output_of_window(self) -> str | None:
        """The output the current window sits on, or None when no window has been measured.

        A maximized window has no measurable border, so `window_geometry` reports no box for it; callers that
        need the output in that state keep the one they measured **before** maximizing."""
        if not self.window:
            return None
        return self._output_under(self.window[0] + self.window[2] // 2,
                                  self.window[1] + self.window[3] // 2)

    # ------------------------------------------------------- window placement across outputs

    #: the smallest box this workflow will call a settings window.  Measured on 24.04: the window is about
    #: `1057 x 797` (bundle `20261226T053021Z-9d8523`), so ~840k px.  The floor is not for margin - it is
    #: because the first version of the placement probe accepted a `17 x 13` box at `[985, 10]` as "the window
    #: on eDP-1" and reported success.  That box is the panel's clock digits: the launch had not produced a
    #: window, and a diff against a frame with no window in it always finds *something*.  A placement claim
    #: needs a window-shaped measurement.
    MIN_WINDOW_AREA_PX = 100_000

    def measure_window(self, *, item_id: str, step: str = "window-box") -> dict[str, Any]:
        """Where the open window is now: its box, and the output under its centre.

        The box is the region that differs from the frame captured with **no window on the desktop**
        (`self.baseline`), which is how the harness has measured this window since the first identity check.
        It keeps working across a move, because the region the window left behind returns to the desktop.
        A box below `MIN_WINDOW_AREA_PX` is reported as no window, with what was found beside it.
        """
        if self.baseline is None:
            return {"window": None, "on": None, "note": "no windowless baseline: nothing to diff against"}
        frame, _ = self._shoot(item_id, "verify", step)
        if frame is None:
            return {"window": None, "on": None, "note": "no frame"}
        _total, boxes = changed(self.baseline, frame)
        box = boxes[0] if boxes else None
        if box and box[2] * box[3] < self.MIN_WINDOW_AREA_PX:
            return {"window": None, "on": None, "found": box,
                    "note": f"the largest changed region is {box[2]}x{box[3]}, below "
                            f"{self.MIN_WINDOW_AREA_PX} px: that is not a window"}
        if not box:
            return {"window": None, "on": None, "note": "nothing differs from the windowless baseline"}
        self.window = box
        return {"window": box, "on": self._output_of_window()}

    def move_window_to_output(self, wanted: Output, *, item_id: str,
                              max_presses: int = 6) -> dict[str, Any]:
        """Put the open window on `wanted` with COSMIC's own `MoveToOutput` chord, and verify by the box.

        Repetition is only paid for once it is earned: the chord is pressed **once**, the window is re-measured,
        and the loop continues only if that press moved it.  Two presses that leave the box unchanged end the
        attempt, because a chord that does not move the window will not move it six times.  Nothing here trusts
        the input: the answer is always the measured box and the output under its centre.
        """
        here = self.measure_window(item_id=item_id, step="05-move-before")
        if here["window"] is None:
            return {"attempted": False, "reached": False, "presses": [], "start": here,
                    "note": here.get("note") or "no window measured"}
        if here["on"] == wanted.name:
            return {"attempted": False, "reached": True, "presses": [], "start": here}

        presses: list[dict[str, Any]] = []
        box = here["window"]
        for _ in range(max_presses):
            direction = self._direction_toward(box, wanted)
            modifiers, keysym = MOVE_TO_OUTPUT_CHORDS[direction][:-1], MOVE_TO_OUTPUT_CHORDS[direction][-1]
            script = [f"keydown {modifier}" for modifier in modifiers]
            script.append(f"key {keysym}")
            script.extend(f"keyup {modifier}" for modifier in reversed(modifiers))
            send_keys(script)
            time.sleep(SETTLE["enter"])
            after = self.measure_window(item_id=item_id, step=f"06-move-{direction}-{len(presses) + 1}")
            moved = bool(after["window"]) and after["window"] != box
            presses.append({"direction": direction, "chord": "+".join(MOVE_TO_OUTPUT_CHORDS[direction]),
                            "window": after["window"], "on": after["on"], "moved": moved,
                            "note": after.get("note")})
            if after["on"] == wanted.name:
                return {"attempted": True, "reached": True, "presses": presses, "start": here}
            if not moved and len(presses) >= 2 and not presses[-2]["moved"]:
                break
            if after["window"]:
                box = after["window"]
        return {"attempted": True, "reached": False, "presses": presses, "start": here,
                "note": f"the chord did not put the window on {wanted.name}"}

    @staticmethod
    def _direction_toward(box: Sequence[int], wanted: Output) -> str:
        """Which arrow moves a window's box toward another output, from measured geometry only.

        The larger axis wins, because `MoveToOutput` takes one direction per press and a diagonal arrangement
        (the 24.04 pair sits side by side at the same y) resolves on x.  Ties go horizontal, which is how both
        lab boxes are arranged.
        """
        centre_x, centre_y = box[0] + box[2] // 2, box[1] + box[3] // 2
        width, height = wanted.logical
        target_x, target_y = wanted.position[0] + width // 2, wanted.position[1] + height // 2
        if abs(target_x - centre_x) >= abs(target_y - centre_y):
            return "Right" if target_x > centre_x else "Left"
        return "Down" if target_y > centre_y else "Up"

    def _looks_tiled(self, geometry: dict[str, Any]) -> tuple[bool | None, dict[str, Any]]:
        """Is this window's box the whole width of its output?  See `set_tiling`."""
        window = geometry.get("window")
        if not window:
            return None, {"width_fraction": None}
        name = geometry.get("on_output") or self._output_under(window[0], window[1])
        output = next((item for item in self.outputs if item.name == name and item.enabled), None)
        if output is None:
            return None, {"width_fraction": None, "note": "the window's output is unknown"}
        fraction = window[2] / float(output.logical[0])
        return fraction >= self.TILED_WIDTH_FRACTION, {"width_fraction": round(fraction, 3),
                                                       "output": output.name,
                                                       "output_width": output.logical[0]}

    def maximize_window(self, *, item_id: str) -> WorkflowResult:
        """Super+M: the "maximize a window" the checklist asks for in items 12 and 14.

        It matters for auto-hide because the panel or dock only has something to hide behind once a window
        reaches it - measured on 24.04, toggling the switch on an empty desktop wrote
        `autohide = OnOverlap` and changed the panel strip by 0 px.

        The chord comes from the shipped defaults, not from memory (see `WINDOW_SHORTCUTS`), and the result
        is verified by the window's own area growing: a press that leaves the area alone is reported as a
        failure rather than trusted, which is what caught Super+Up being `Focus(Up)`.
        """
        report = self.chord("maximize", item_id=item_id)
        grew = report["geometry_grew"]
        return WorkflowResult(grew, item_id,
                              f"Super+M: window {report['geometry_before'].get('window')} -> "
                              f"{report['geometry_after'].get('window')}, area "
                              f"{report['geometry_before'].get('area')} -> "
                              f"{report['geometry_after'].get('area')}", report)

    def unmaximize_window(self, *, item_id: str) -> WorkflowResult:
        """Super+M again - the shipped defaults have no `Unmaximize` entry, so the same chord toggles it
        back.  Used by cleanup and by items 12/14's 'disable tiling' half, and verified by the window's
        area shrinking."""
        report = self.chord("unmaximize", item_id=item_id)
        return WorkflowResult(report["geometry_shrank"], item_id,
                              f"Super+M (toggle back): window {report['geometry_before'].get('window')} "
                              f"-> {report['geometry_after'].get('window')}", report)

    def window_state(self, *, item_id: str) -> dict[str, Any]:
        """One readable picture of the desktop: the window's box and what the panel strip says.

        Items 11-16 are all about the same relation - does a window cover the panel or the dock, and is
        that strip drawn or not - so both halves are taken together, from the same frame.
        """
        geometry = self.window_geometry(item_id=item_id, phase="verify")
        band = self.panel_band(item_id=item_id)
        return {"geometry": geometry, "panel": band}

    def toggle_tiling(self, *, item_id: str) -> WorkflowResult:
        """Super+Y: COSMIC's tiling shortcut, which is what the checklist's "Enable tiling" means.

        This is a *toggle* and, measured 2026-12-22, no config key under `~/.config/cosmic` or
        `~/.local/state/cosmic` records which way it is set (the only CosmicComp keys are
        `autotile_behavior` and `xkb_config`), so the workspace's tiled state can only be read from the
        window's own box.  One press plus the geometry before and after is the evidence.
        """
        report = self.chord("tile_workspace", item_id=item_id)
        moved = report["geometry_grew"] or report["geometry_shrank"] or bool(report["keys_touched"])
        return WorkflowResult(moved, item_id,
                              f"Super+Y: window {report['geometry_before'].get('window')} -> "
                              f"{report['geometry_after'].get('window')}, config keys "
                              f"{report['keys_touched']}", report)

    def enable_tiling(self, *, item_id: str) -> WorkflowResult:
        """The checklist's "Enable tiling"; see `set_tiling` for how the state is read."""
        return self.set_tiling(True, item_id=item_id)

    def disable_tiling(self, *, item_id: str) -> WorkflowResult:
        """The checklist's "Disable tiling" - the same toggle, asked for the other way."""
        return self.set_tiling(False, item_id=item_id)

    # -------------------------------------------------------------------- text entry
    def edit_row(self, label: str, value: str, *, item_id: str, submit: str = "tab",
                 page_guard: str | None = None, offsets: Sequence[int] = (24, 40, 56, 88, 120),
                 witnesses: Sequence[str] = ()) -> WorkflowResult:
        """Edit the text field a row carries, through the row's own edit affordance.

        The correction that forced this method, from the user on 2026-12-22 and confirmed by what the runs
        had measured: clicking a row's **label** does not put the caret in its text box.  System -> About
        -> `Device name pop-os` looks like an editable row, and typing after clicking it sends the keys to
        the **search field** at the top of the sidebar instead.  Measured evidence for that, which earlier
        runs recorded without understanding it: after typing, the content region's words read
        `Toggle magnifier on/off in applet on the panel` and `ec ae |` - that is a search-results page, and
        `hostnamectl --static` never moved.

        So the affordance is *located* and then confirmed by *effect*, and focus is established before
        anything is committed:

        1. OCR finds the row's words, and the band **to the right of the row's value** becomes the search
           region for `harness.gui.locate`: OpenCV segments the shapes in that region, each is marked with a
           colour+shape identity, and the configured multimodal model is asked which mark is "the icon that
           lets this row's text be edited".  A failed aim is excluded and the question is asked again; when the
           segmentation finds nothing, the model is instead asked what text sits next to the control and OCR
           looks for that.  The stop condition is never the model's confidence - it is step 2.

           That is the intended route, and it replaced an interim one.  The version that first got this item
           passing located the icon as geometry: ink runs - columns in that band differing from the band's own
           background - aimed at directly.  It worked, and it is kept as the fallback tier, but it only proves
           "not background", not "edit affordance".  Both are older than the guess they replaced: the first
           version used the value's centre and points 24-120 px in from the content area's right edge, which on
           24.04 were x = 2790 and 3284-3380 while the pencil's ink spans 3165-3220, so every guess landed
           beside the icon, which is why this item could never establish its own precondition.
        2. click the aim, type the value, and measure the row's own band again., type the value, and measure the row's own band again.  Accepted if the band now
           **reads** the value (measured: `pop-os-gt` appears in it on both boxes) or if it repainted at least
           `ROW_FOCUS_PX` (measured 332 px on 24.04, 383 px on 26.04), the second witness there for a release
           whose 7 px text this OCR misreads.  A candidate that does neither is not an entry, and Escape is
           sent before the next one;
        3. `page_guard` is a phrase that has to stay on screen.  If it disappears, the keystrokes navigated
           somewhere (the search field is the usual place), and that is recorded as the candidate's
           failure rather than allowed to contaminate the next one;
        4. only then is the value committed - Tab blurs the entry; Enter is **not** used on this page
           because measured, Enter on the About page activates a control and navigates away.

        The row band is the witness throughout, so "the locator could not reach the entry" is a separate,
        reported outcome from "the product did not apply the value" - and its evidence (the annotated sheets
        the model was shown, its raw replies, every candidate the segmentation offered, and the per-aim pixel
        counts) is saved in the bundle even when the search fails.
        """
        found = self._find_row(label, item_id=item_id)
        if not found:
            return WorkflowResult(False, item_id,
                                  f"the row {label!r} was not readable, so it cannot be edited",
                                  {"label": label, "found": False})
        frame, box, row = found
        label_word = min(row, key=lambda word: word.box[0])
        value_word = max(row, key=lambda word: word.box[0] + word.box[2])
        y = label_word.box[1] + label_word.box[3] // 2
        right_edge = box[0] + box[2]
        band = [label_word.box[0], label_word.box[1] - 12, right_edge - label_word.box[0], 36]
        # Where the edit affordance actually is, measured rather than guessed.  The candidates an earlier
        # version tried were `value centre` and points 24-120 px in from the content area's right edge, and
        # on 10.17.90.120 (24.04) those were x = 2790 and 3284-3380 while the pencil's ink spans x =
        # 3165-3220, centred at 3192, y = 310: every candidate landed beside the icon, never on it, so the
        # entry never took focus and the item skipped with "no point along the row put the caret in an
        # entry" - a locator gap that had nothing to do with the product.
        # The band the affordance is searched for in, and why its old shape missed the icon on 26.04: see
        # `_affordance_band`.  Height comes from the icon, never from the OCR word box.
        scan_left, scan_top, scan_width, scan_height = self._affordance_band(
            label_word, value_word, right_edge)
        scan = [scan_left, scan_top, scan_width, scan_height]
        before_witness = {command: run_witness(command)["answer"] for command in witnesses}
        attempts: list[dict[str, Any]] = []
        state = {"frame": frame}
        # The icon ink in the widened band, measured once, before anything aims.  It serves two purposes: the
        # fallback candidate list, and snapping every other candidate (including the model's own marks) onto the
        # ink's vertical centre - see `snap_point`.
        icon_runs = self._ink_runs(state["frame"], scan)

        def snap_point(x: int, aim_y: int) -> tuple[int, int, dict[str, Any] | None]:
            """Move an aim onto the icon ink that contains it, and onto that ink's own vertical centre.

            The model's marks were *close*: over the annotated sheet for that 26.04 item it answered
            `red (1703, 369)` and `green (1780, 365)` for the pencil at x 1701-1731 - the x is right, the y is
            12-38 px below the ink, which spans 327-357.  A mark on a scaled sheet cannot be more precise than
            the mark, so the pixels get the last word: the aim moves to the ink's centre, and both the proposal
            and the aim used are recorded.  A model answer with no ink near it is left alone.
            """
            for run in icon_runs:
                if run["left"] - 12 <= x <= run["right"] + 12:
                    return run["x"], run["y"], run
            return x, aim_y, None

        def try_point(x: int, aim_y: int) -> tuple[bool, dict[str, Any]]:
            """One aim on the row, judged only by what it does to the row's own band.

            This is the stop condition for the perception loop in `harness.gui.locate`, and it is deliberately
            the same measurement the old candidate list used: after clicking, type the value and re-read the
            band.  Accepted if the band now **reads** the value (`pop-os` -> `pop-os-gt` on both boxes) or if it
            repainted at least `ROW_FOCUS_PX` px (measured 332 px on 24.04, 383 px on 26.04) - the pixel
            witness exists because this OCR misreads the row's own label (`Device name` as `pevice name`), so a
            legibility-only check used to reject clicks that had genuinely focused the entry.  A rejected aim
            gets Escape, and if the page guard vanished the keystrokes went to the search field, so the page is
            rebuilt before the next aim.
            """
            aim_x, aim_y, snapped = snap_point(x, aim_y)
            self._click_frame(aim_x, aim_y, note=f"affordance aim x={aim_x}", item_id=item_id)
            time.sleep(1.0)
            type_text(value, delay=0.09)
            time.sleep(1.0)
            probe_frame, _ = self._shoot(item_id, "verify", "typed-in-row")
            current = state["frame"]
            crop = crop_box(probe_frame, band)
            row_reads = ocr_line(crop, [0, 0, band[2], band[3]]) if crop is not None else ""
            band_pixels = (changed(crop_box(current, band), crop)[0]
                           if crop is not None and crop.size else 0)
            guarded = True
            if page_guard:
                guard_words = words_in_region(probe_frame, content_box(self.window))
                guarded = bool(find_phrase(guard_words, page_guard, region=content_box(self.window)))
            took_value = (value.split()[0].lower() in row_reads.lower()
                          or band_pixels >= self.ROW_FOCUS_PX)
            ok = bool(took_value and guarded)
            attempts.append({"candidate": f"x={aim_x},y={aim_y}", "x": aim_x, "y": aim_y,
                             "proposed_as": f"x={x},y={aim_y}" if snapped else None,
                             "snapped_to_ink": [snapped["left"], snapped["right"], snapped["top"],
                                               snapped["bottom"]] if snapped else None,
                             "row_reads": row_reads,
                             "row_pixels": band_pixels, "took_value": took_value,
                             "page_still_expected": guarded, "focused_entry": ok})
            if ok:
                state["frame"] = probe_frame
                return True, {"row_reads": row_reads, "row_pixels": band_pixels}
            key("escape")
            time.sleep(0.8)
            if not guarded:
                # the keystrokes navigated somewhere else - on this page that means the search field -
                # so put the page back before aiming again
                if self.page:
                    self.go_to_page(self.page, item_id=item_id)
                if self.subpage:
                    self.open_subpage(self.subpage, item_id=item_id)
            again = self._find_row(label, item_id=item_id)
            if again:
                state["frame"] = again[0]
            return False, {"row_reads": row_reads, "row_pixels": band_pixels,
                           "page_still_expected": guarded}

        # The intended locator, now that the vision path is proven reachable on both COSMIC boxes: OCR says
        # which row it is, OpenCV proposes the shapes on that row, the multimodal model chooses between them by
        # a colour+shape mark it can actually read (measured 4/5 by *effect*, against 1/5 for the digit marks
        # this framework used to draw), and `try_point` above decides when the loop stops.  A failed aim is
        # excluded and the question is asked again without it.
        #
        # The ink-run scan stays, but now sits *below* the model rather than being the whole method: it is the
        # workaround that got this item passing, it is proven on both boxes (pencil ink at x=3303 on 24.04,
        # x=3624 on 26.04), and with it in the fallback the item still runs when the vision endpoint is down.
        # The old free-standing guesses - the value's centre, and points 24-120 px in from the content area's
        # right edge - are kept only as the last tier: measured on 24.04 those were x=2790 and x=3284-3380
        # while the pencil's ink spans x=3165-3220, so every one of them landed beside the icon.
        # Every candidate without its own ink is aimed at the **band's** centre rather than the text line's
        # mid-y: the failing 26.04 item aimed at y=361 for all nine candidates because that is the row's text
        # centre, while the pencil's ink spans 327-357.  A candidate that does land near ink is moved onto that
        # ink's own centre by `snap_point`, so the two paths agree.
        icon_y = scan_top + scan[3] // 2
        fallback = ([(f"icon ink at x={run['left']}-{run['right']}", run["x"], run["y"])
                     for run in icon_runs]
                    + [(f"right edge - {offset}", right_edge - offset, icon_y) for offset in offsets]
                    + [(f"{offset} px past the value", value_word.box[0] + value_word.box[2] + offset, icon_y)
                       for offset in (16, 32)])
        affordance = locate(
            state["frame"], "",
            "the icon that lets this row's text be edited, on this row, just to the right of its value",
            region=scan,
            verify=try_point,
            fallback=fallback,
            artifacts=self.artifacts,
            item_id=item_id,
            phase="verify",
            step="affordance",
            extra_context=("The row reads: " + " ".join(word.word for word in row)
                           + ". An edit affordance here is a small outline icon (a pencil), not a word.\n"),
        )
        focused_at = affordance["aim"]
        row_text = attempts[-1]["row_reads"] if attempts else ""

        if focused_at is None:
            best_pixels = max((attempt["row_pixels"] for attempt in attempts), default=0)
            report = {"label": label, "attempts": attempts, "focused": None, "y": y, "band": band,
                      "affordance_scan": scan,
                      "affordance_location": affordance,
                      "note": "this is a locator gap, not a product verdict: the keystrokes went "
                              "elsewhere (on COSMIC Settings, usually the search field).  "
                              "`affordance_location.rounds` holds every candidate the segmentation offered, "
                              "what the model answered for each, and what the aim did, so the aim can be "
                              "checked against the annotated sheets in this bundle"}
            if self.artifacts is not None:
                # Saved on the way out as well as on the way through.  The first version of this method saved
                # its report only when it succeeded, so every "could not establish the entry" skip left no
                # evidence in the bundle at all: the candidate list existed only in the run log, which is why
                # this item's skips could not be reviewed against the screenshots.
                self.artifacts.save_detection(item_id, "verify", report, step="edit-row-failed")
            tried = [(attempt["candidate"], attempt["row_pixels"], attempt["page_still_expected"],
                      attempt["focused_entry"]) for attempt in attempts]
            # Which half failed changes what the next person does, and the old message said the wrong half.
            # Measured on 26.04 (bundle `20261226T064413Z-d3e102`): the two hostname items skipped with
            # "typing never repainted the row (best 21319 px, needs 250)" - a sentence that contradicts its own
            # numbers.  Those candidates *did* make the row answer (21319 and 23611 px, both far past the 250 px
            # floor); what rejected them was the page guard, because the phrase that has to stay on the page
            # vanished - the keystrokes went to the search field, which is the known failure of this row.
            answered = [attempt for attempt in attempts if attempt["took_value"]]
            navigated = [attempt for attempt in answered if not attempt["page_still_expected"]]
            if navigated:
                detail = (f"{len(navigated)} of {len(attempts)} point(s) did make {label!r} answer "
                          f"({[attempt['candidate'] for attempt in navigated]} at "
                          f"{[attempt['row_pixels'] for attempt in navigated]} px, past the "
                          f"{self.ROW_FOCUS_PX} px floor), but the page guard {page_guard!r} vanished while "
                          f"typing: the click focused something that is not this row's entry - on this page "
                          f"that is the sidebar search field")
            elif answered:
                detail = (f"{len(answered)} point(s) made the row answer without the guard failing, and none "
                          f"was accepted: {[(attempt['candidate'], attempt['row_pixels']) for attempt in answered]}")
            else:
                detail = (f"typing never repainted the row (best {best_pixels} px, needs "
                          f"{self.ROW_FOCUS_PX})")
            return WorkflowResult(False, item_id,
                                  f"no point along the {label!r} row put the caret in an entry: {detail}.  "
                                  f"Candidates (candidate, row px, guard held, accepted): {tried}",
                                  report)

        if submit == "tab":
            key("tab")
        elif submit == "enter":
            key("return")
        elif submit == "blur":
            self._click_frame(box[0] + 8, max(0, band[1] - 40), note="click away to blur the entry",
                              item_id=item_id)
        time.sleep(2.2)
        after_witness = {command: run_witness(command)["answer"] for command in witnesses}
        final_frame, _ = self._shoot(item_id, "verify", "after-commit")
        crop = crop_box(final_frame, band)
        final_row = ocr_line(crop, [0, 0, band[2], band[3]]) if crop is not None else ""
        report = {"label": label, "value": value, "attempts": attempts, "focused": focused_at,
                  "focused_from": affordance["source"], "model_calls": affordance["model_calls"],
                  "affordance_location": affordance,
                  "y": y, "band": band, "row_after_typing": row_text, "row_after_commit": final_row,
                  "witness_changes": [{"command": command, "before": before_witness[command],
                                       "after": after_witness[command]}
                                      for command in witnesses
                                      if after_witness[command] != before_witness[command]]}
        if self.artifacts is not None:
            self.artifacts.save_detection(item_id, "verify", report, step="edit-row")
        return WorkflowResult(True, item_id,
                              f"edited {label!r} to {value!r} through the affordance at x={focused_at[0]}, "
                              f"located by {affordance['source']} in {affordance['model_calls']} model "
                              f"call(s); row now reads {final_row!r}, "
                              f"{len(report['witness_changes'])} witnesses moved", report)

    #: how much of a row has to repaint for a click to count as having put the caret in an entry on it.
    #: Measured, clicking the About page's edit pencil and typing: **332 px** of the row band on 24.04
    #: (x=3303) and **383 px** on 26.04 (x=3624).  250 sits below both.  An earlier value of 600 was above the
    #: only thing ever measured, so this fallback could never have fired - the pass on this item came from the
    #: text witness plus `hostnamectl --static`, and the pixel figure is recorded as a cross-check, not as the
    #: claim.  A hover highlight on a non-entry row is what it is meant to reject, and that figure has not been
    #: measured on this page: the loop stops at the first candidate that works, so no rejected-candidate count
    #: was recorded here.
    ROW_FOCUS_PX = 250
    #: how tall a row's edit affordance is allowed to be, and so how tall the search band around it has to
    #: be.  Measured on both COSMIC boxes: the pencil's box is **14 px tall** (24.04: x=3295-3312, y=327-341;
    #: 26.04: x=3829-3846, y=289-303), so a band built from the text's own 7 px height cannot segment it.
    ICON_HEIGHT = 36
    #: how far back from a row's right edge its edit affordance is searched for.  Measured as the distance from
    #: the row's right edge to the pencil's ink: **74-104 px** on the 26.04 single-output arrangement (right edge
    #: 1805, pencil x 1701-1731) and **170-225 px** on 24.04's scale-2 arrangement (pencil x 3165-3220, the row's
    #: right edge near 3390).  260 covers both.  It cannot be derived from the value word's box, which is the
    #: mistake this replaces: on 26.04 that box reached *past* the icon, so a band starting 8 px right of it began
    #: 22 px inside the icon and found nothing.  The cost of the wider band is that the value's own ink can
    #: become a candidate; each candidate is judged by effect and rejected in one aim.
    AFFORDANCE_REACH_PX = 260

    def _affordance_band(self, label_word, value_word, right_edge: int) -> tuple[int, int, int, int]:
        """The box a row's edit affordance is searched for in, from the row's own measured words.

        Both edges of this box were wrong once, and the 26.04 single-output run is what proved it (bundle
        `20261226T064413Z-d3e102`, item `system.hostname_changes`).  The band that run searched was
        `[1723, 343, 82, 36]`, and the segmentation found nothing in it; the annotated sheet saved by that same
        item, looked at afterwards, plainly draws the pencil at x ≈ 1701-1731, y ≈ 327-357.  So the band began
        22 px **right of the icon's left edge** and 16 px below its top, which is enough to miss it entirely:
        the value word's OCR box reaches past the icon on that arrangement, so a band starting "8 px right of the
        value" starts inside the icon, and the icon's ink sits **above** the text line's mid-y, so a band
        centred on the text misses it vertically too.

        The rule that replaces it derives nothing from the value word's right edge except as an upper bound: the
        band starts at whichever is further left - just past the value, or a fixed reach back from the row's
        right edge (`AFFORDANCE_REACH_PX`, measured) - and its height is one icon above and below the text.
        """
        left = min(value_word.box[0] + value_word.box[2] + 8,
                   right_edge - self.AFFORDANCE_REACH_PX)
        top = max(0, label_word.box[1] - self.ICON_HEIGHT)
        return left, top, right_edge - left, label_word.box[3] + self.ICON_HEIGHT + 8
    #: an unlabelled icon on a row is treated as this wide, in ink columns; see `_ink_runs`.  Measured, the
    #: About page's pencil spans 55 columns, and the gaps between words on that row are wider than 8.
    ICON_MIN_INK_COLUMNS = 8

    def _ink_runs(self, frame, band: Sequence[int]) -> list[dict[str, Any]]:
        """Runs of columns that hold ink inside `band`, in frame coordinates.

        This is how the harness aims at something OCR cannot name.  COSMIC puts an **icon** on an editable
        row - the About page's `Device name pop-os` row carries a pencil at x 3165-3220 - and a word search
        will never find it, so the affordance is located as geometry: within the band to the right of the
        row's value, the columns that differ from that band's own background colour, grouped into runs.  The
        run centres become click candidates, and the runs themselves are saved, so a wrong aim can be checked
        against the frame instead of argued about.

        No model is involved, and nothing is assumed about colour: the background is this band's most common
        colour, measured from the crop, so a dark or light theme and any user accent behave the same.
        """
        crop = crop_box(frame, band)
        if crop is None or not crop.size:
            return []
        import numpy as np

        flat = crop.reshape(-1, crop.shape[2])
        # the band's background, per channel: the modal colour of the crop.  quantize to 8 levels so anti-
        # aliased text and icons do not each become their own mode
        quantized = (flat // 8).astype(np.int32)
        codes = quantized[:, 0] * 1024 + quantized[:, 1] * 32 + quantized[:, 2]
        values, counts = np.unique(codes, return_counts=True)
        palette = np.array([[(code // 1024) * 8 + 4, ((code // 32) % 32) * 8 + 4, (code % 32) * 8 + 4]
                            for code in values], dtype=np.float64)
        background = palette[int(np.argmax(counts))]
        distance = np.abs(flat.astype(np.float64) - background).max(axis=1)
        ink = (distance > 48).reshape(crop.shape[0], crop.shape[1])
        columns = ink.mean(axis=0)
        runs: list[dict[str, Any]] = []
        start = None

        def close_run(start: int, end: int) -> dict[str, Any]:
            """One run's box, including the vertical centre of **its own ink**.

            The vertical figure is the part that was missing.  Every aim in the failing 26.04 item used the
            text line's mid-y (361); the pencil's ink spans y ≈ 327-357, so all of them landed 15-30 px below
            the icon.  Aiming at the ink's own centre is the only vertical measurement available for something
            OCR cannot name.
            """
            band_rows = ink[:, start:end]
            rows = np.flatnonzero(band_rows.mean(axis=1) > 0.05)
            centre = int(rows.mean()) if rows.size else crop.shape[0] // 2
            return {"left": band[0] + start, "right": band[0] + end - 1,
                    "ink_columns": end - start,
                    "top": band[1] + int(rows[0]) if rows.size else band[1],
                    "bottom": band[1] + int(rows[-1]) if rows.size else band[1] + crop.shape[0],
                    "x": band[0] + (start + end) // 2, "y": band[1] + centre}

        for index, value in enumerate(columns):
            if value > 0.08 and start is None:
                start = index
            elif value <= 0.08 and start is not None:
                if index - start >= self.ICON_MIN_INK_COLUMNS:
                    runs.append(close_run(start, index))
                start = None
        if start is not None and crop.shape[1] - start >= self.ICON_MIN_INK_COLUMNS:
            runs.append(close_run(start, crop.shape[1]))
        return runs

    def _find_row(self, label: str, *, item_id: str):
        """The row that reads `label`: its words, in the content area of the current page."""
        if not self.window:
            return None
        frame, _ = self._shoot(item_id, "verify", "row-words")
        box = content_box(self.window)
        words = words_in_region(frame, box)
        hits = find_phrase(words, label, region=box) or find_phrase(words, label.split()[-1],
                                                                   region=box)
        if not hits:
            return None
        first = hits[0]["first"]
        return frame, box, [first] + hits[0]["line"]

    # -------------------------------------------------------------------- drag

    def strip_snapshot(self, *, edge: str = "top", item_id: str | None = None, height: int = 40,
                       output: str | None = None, evidence: bool = False
                       ) -> tuple[object | None, list[int] | None]:
        """One edge strip of one output as a frame, plus its box - for pixel comparisons.

        Used by the panel and dock auto-hide items: "takes effect immediately" means the strip changed
        without the shell restarting, which is a pixel question about a known box.  The panel is the
        top edge and the dock the bottom one (measured: Desktop -> Dock reads `Position Bottom on
        screen`), so both are the same measurement with a different edge.
        """
        frame, _ = self._shoot(item_id, "verify", f"{edge}-strip", evidence=evidence)
        if frame is None:
            return None, None
        if not self.outputs:
            self._layout(item_id)
        # Read the strip on the output the window is on, unless the caller names one.  Taking the first
        # enabled output is what made the dock item on 10.17.90.120 measure 0 px and then fail: the window
        # was tiled at `[1925, 38, 1911, 1090]`, i.e. on eDP-1, while the first enabled output is HDMI-A-1,
        # so the crop at `[0, 990, 1920, 90]` was the bottom of a different screen - one with nothing
        # overlapping its dock.  An auto-hide claim is about one surface, so the window, the overlap and the
        # witness all have to be on the same one.
        wanted = output or self._output_of_window()
        target = None
        for candidate in self.outputs:
            if candidate.enabled and (wanted is None or candidate.name == wanted):
                target = candidate
                break
        if target is None:
            return None, None
        enabled = [out for out in self.outputs if out.enabled]
        origin_x = min(out.position[0] for out in enabled)
        origin_y = min(out.position[1] for out in enabled)
        x = target.position[0] - origin_x
        y = (target.position[1] - origin_y) if edge == "top" else \
            (target.position[1] - origin_y + target.logical[1] - height)
        box = [x, y, target.logical[0], height]
        return frame[max(0, y):y + height, max(0, x):x + box[2]], box

    def panel_snapshot(self, *, item_id: str | None = None, height: int = 40,
                       output: str | None = None, evidence: bool = False
                       ) -> tuple[object | None, list[int] | None]:
        """The top edge strip - the panel.  See `strip_snapshot`.  `evidence=True` archives the crop: do it
        when the crop is what a verdict is measured from, not when it is only being OCR'd."""
        return self.strip_snapshot(edge="top", item_id=item_id, height=height, output=output,
                                    evidence=evidence)

    def dock_snapshot(self, *, item_id: str | None = None, height: int = 80,
                      output: str | None = None, evidence: bool = False
                      ) -> tuple[object | None, list[int] | None]:
        """The bottom edge strip - the dock.  See `strip_snapshot`."""
        return self.strip_snapshot(edge="bottom", item_id=item_id, height=height, output=output,
                                    evidence=evidence)

    def panel_band(self, *, item_id: str | None = None, height: int | None = None,
                   output: str | None = None, edge: str = "top",
                   evidence: bool = False, model_fallback: bool = False) -> dict[str, Any]:
        """Read one edge strip as text, on every enabled output and at a few heights.

        The panel is the out-of-band witness for the time-format and power-applet items: COSMIC draws a
        panel on every output, and the clock in it is what a person checks.  Measured on both COSMIC
        boxes the band reads `Workspaces Applications Dec 22, 11:19AM` - 12-hour, the default - which is
        the before-state for the 24-hour and seconds items.

        The crop cannot be hard-coded, and the measurement that proved it is the 26.04 run: there the
        band of one output OCR'd to `Applications | | | | | uv i o <4`, which is a panel the harness
        cannot read rather than a clock the product is not drawing.  Outputs differ by scale (100 % vs
        150 % vs 200 %) and the panel's height differs with them, so every enabled output is tried at
        40, 56 and 72 px, all readings are kept, and `text` is the most legible one.  `output` and
        `height` say where it came from, which is what a later pixel comparison needs.

        `edge` picks which edge of the output to read, because the dock item needs the **bottom** band.  It
        was added after the dock test read the panel instead of the dock: its pixel crop came from the bottom
        edge while its text came from this method's top-edge crop, so the two halves of one measurement were
        taken from different strips, and the log printed panel words (`Dec 22, 3:32PM`) as if they were the
        dock's.

        Which reading wins is decided by plausibility before length - see `pick_band_reading` - and the result
        carries `plausible_clock`.  That field exists because on 26.04 a scale-1 band's 13 px text is not
        readable by tesseract at all (up-scales 3-8, psm 6/7/11, normal and inverted, sliding windows,
        autocontrast and a threshold all returned `- = ~` noise), and two items were decided by the noise string
        `'I ea ae eee'` before it said so.  With `model_fallback=True` - which the items whose verdict *is* the
        drawn text ask for - the crop also goes to the model, which reads it.  A caller that gets
        `plausible_clock: False` has a reading gap in front of it and has to report it as one.
        """
        if not self.outputs:
            self._layout(item_id)
        if not self.outputs:
            return {"text": None, "note": "no layout: the strip cannot be read"}
        enabled = [out for out in self.outputs if out.enabled]
        targets = enabled if output is None else [out for out in enabled if out.name == output]
        if not targets:
            return {"text": None, "note": f"no enabled output named {output!r}"}
        heights = (height,) if height else PANEL_BAND_HEIGHTS
        readings: list[dict[str, Any]] = []
        crops: dict[tuple[str, int], tuple[Any, list[int]]] = {}
        # OCR on this surface is bimodal, not absent, so the crop set is taken twice if the first pass read no
        # clock.  Measured on 26.04: the same output at the same 40 px band produced
        #     'Workspaces Applications Dec 25, 10:30PM'   (52 characters, plausible, bundle 20261226T052609Z)
        # and, from a different capture of the same strip,
        #     'I ea ae eee'  /  ''  /  'eee'              (11 / 0 / 3 characters, bundle 20261226T015320Z)
        # with the underlying pixels plainly legible in both.  A second capture costs about two seconds; the
        # model fallback below costs tens, so it is the second net rather than the first.
        for attempt in (1, 2):
            readings, crops = [], {}
            for target in targets:
                for band_height in heights:
                    strip, box = self.strip_snapshot(edge=edge, item_id=item_id, height=band_height,
                                                     output=target.name)
                    if strip is None or box is None or strip.size == 0:
                        continue
                    crops[(target.name, band_height)] = (strip, box)
                    text = ocr_line(strip, [0, 0, box[2], box[3]]) or ""
                    readings.append({"output": target.name, "box": box, "height": band_height,
                                     "edge": edge, "scale": target.scale, "text": text,
                                     "characters": len(text), "how": "ocr", "capture": attempt})
            if not self._band_needs_another_look(readings, edge=edge):
                break
            if attempt == 1:
                print(f"  [band] nothing readable in any {edge} band read "
                      f"({[r['text'][:24] for r in readings]}); re-capturing once before asking the model",
                      flush=True)
        if not readings:
            return {"text": None, "note": "no strip could be cropped from any enabled output"}
        if model_fallback and self._band_needs_another_look(readings, edge=edge):
            # No reading of any band contains a clock-shaped token.  Before that becomes a verdict about what
            # the panel draws, ask the model what the strip says: on the 26.04 box a scale-1 panel's 13 px text
            # OCRs to `- = ~` noise at every upscale and psm tried, while the same crop at 3x is plainly
            # `Dec 25, 7:58 PM`.  Only on request: a model call costs tens of seconds, and the slider and
            # auto-hide items measure the strip's geometry, where a failed text read costs them nothing.
            model_reading = self._band_with_model(crops=crops, edge=edge, item_id=item_id)
            if model_reading is not None:
                readings.append(model_reading)
        best = pick_band_reading(readings)
        if best is None:
            return {"text": None, "note": "no strip could be cropped from any enabled output"}
        if self.artifacts is not None and item_id:
            self.artifacts.save_detection(item_id, "verify", best, step=f"{edge}-band")
        # Geometry of what was read, so a claim about the panel can be checked against a number and not only
        # against a picture: the height of the strip and the height of the text drawn in it.  The panel size
        # slider is supposed to change both, and *which way* they move is the difference between "the control
        # works" and "the control is inverted" - on 2026-12-23 a move that wrote `size=S` and slid the handle
        # toward `Small` was reported by the watcher as the desktop getting **bigger**.
        #
        # Measured from the crop of the reading that won, not from the last crop the loop tried: that is the
        # same mistake the `edge` parameter had to be added to fix (the pixel half of a measurement taken from
        # a different strip than the text half).
        box = best["box"]
        winner = crops.get((best["output"], best["height"]))
        strip = winner[0] if winner else strip
        heights, y_extremes = [], []
        try:
            read = [entry for entry in read_words(strip)
                    if len((entry.word or "").strip()) >= 3 and entry.box[3] > 0]
            heights = [entry.box[3] for entry in read]
            if read:
                # Where the drawn text actually sits in the frame: its top and bottom edges.  The band height
                # is which crop OCR preferred; these two numbers are what the strip really occupies, and the
                # gap between them is what tells a size change from a re-crop.
                y_extremes = [box[1] + min(entry.box[1] for entry in read),
                              box[1] + max(entry.box[1] + entry.box[3] for entry in read)]
        except OcrUnavailable:
            heights, y_extremes = [], []
        best["strip_height_px"] = int(box[3]) if box else None
        best["text_height_px"] = int(sorted(heights)[len(heights) // 2]) if heights else None
        best["text_word_heights"] = sorted(heights)[:8]
        best["text_y_min"], best["text_y_max"] = (y_extremes[0], y_extremes[1]) if y_extremes else (None, None)
        if evidence and self.artifacts is not None and item_id:
            # The crop itself, not only what OCR said about it.  A reading that decides a product verdict  A reading that decides a product verdict
            # has to be checkable by looking: "the panel still reads 12-hour" is a claim about pixels, and
            # this page's OCR is exactly the kind that misreads a 7 px clock (`Device name` reads as
            # `pevice name` elsewhere on this UI).  One image per reading - the winning box - not one per
            # output-and-height combination tried.
            frame, _ = self._shoot(item_id, "verify", f"{edge}-band-frame", evidence=True)
            crop = crop_box(frame, best["box"]) if frame is not None else None
            if crop is not None and crop.size:
                import cv2

                from harness.gui.driver import scratch_dir

                destination = Path(scratch_dir()) / (
                    f"band-{edge}-{item_id}-{best['output']}-{best['height']}.png")
                cv2.imwrite(str(destination), crop)
                try:
                    self.artifacts.save_screenshot(item_id, "verify", destination,
                                                   step=f"{edge}-band-strip")
                except Exception as error:  # noqa: BLE001 - losing an artifact must not change a verdict
                    print(f"  [cosmic] could not archive the {edge} band crop: {error}", flush=True)
        return best

    @staticmethod
    def _band_needs_another_look(readings: list[dict[str, Any]], *, edge: str) -> bool:
        """Whether these readings are missing what **this edge** is supposed to draw.

        The top edge is the panel, and what it is for is a clock, so no clock-shaped token means the strip was not
        read: measured on 26.04, the same output at the same 40 px band gave 52 legible characters in one capture
        and `I ea ae eee` in another.

        The bottom edge is the dock, which draws **icons**.  A clock will never appear there, and the first version
        of this retry asked for a second look at every dock read anyway - six `[band] no clock in any bottom band
        read` lines in bundle `20261226T064413Z-d3e102`, each costing a fresh frame set, for a strip that was read
        correctly the first time and whose items measure pixels, not words.
        """
        if not readings or edge != "top":
            return False
        return not any(CLOCK_TOKEN.search(reading.get("text") or "") for reading in readings)

    def _band_with_model(self, *, crops: dict[tuple[str, int], tuple[Any, list[int]]], edge: str,
                         item_id: str | None) -> dict[str, Any] | None:
        """Read the strip with the model when OCR found no clock in any of its crops.

        The crop is sent upscaled 3x, which is the size at which the archived 26.04 band becomes readable - the
        raw 2560x40 crop OCRs to `- = ~` noise at up-scales 3, 4, 6 and 8 with psm 6, 7 and 11, normal and
        inverted, while the 3x copy says `Dec 25, 7:58 PM`.  The tallest crop is the one sent, because that is
        where the drawn text has the most pixels.

        Returns a reading shaped like the OCR ones (`how="model"` instead), or ``None`` when the model gives no
        transcription.  Never raises: a perception failure has to arrive as a missing reading, and the caller
        then reports `plausible_clock: False` so the test skips instead of failing a product claim over text it
        could not read.
        """
        if not crops:
            return None
        (output, band_height), (strip, box) = max(crops.items(), key=lambda entry: entry[0][1])
        try:
            import cv2

            sheet = Path(scratch_dir()) / f"band-{edge}-{item_id}-{output}-{band_height}-model-sheet.png"
            cv2.imwrite(str(sheet), cv2.resize(strip, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC))
            answer = transcribe_with_model(
                str(sheet),
                f"the {edge} edge strip of a COSMIC desktop (the panel), photographed at 3x scale",
                artifacts=self.artifacts, item_id=item_id, phase="verify", step=f"{edge}-band-model",
                extra_context="A COSMIC panel strip normally holds a workspace switcher, an application menu, "
                              "a date and clock somewhere in the middle, and status icons at the right end. ",
            )
        except Exception as error:  # noqa: BLE001 - perception plumbing must not decide a verdict
            print(f"  [band] could not put the {edge} strip in front of the model: {error}", flush=True)
            return None
        text = (answer.get("text") or "").strip()
        if not text:
            print(f"  [band] the model read no text on the {edge} strip of {output}: {answer.get('note')}",
                  flush=True)
            return None
        print(f"  [band] model read of the {edge} strip on {output} (band {band_height} px): {text!r}",
              flush=True)
        return {"output": output, "box": box, "height": band_height, "edge": edge, "scale": None,
                "text": text, "characters": len(text), "how": "model"}

    # ------------------------------------------------------- stale repaint (COSMIC-wide)

    def nudge_pointer(self, x: int, y: int, *, px: int = 6) -> dict[str, Any]:
        """Move the pointer a few pixels around (x, y) without pressing anything.

        Two uses, both measured rather than assumed: it is the trigger for the stale-repaint bug test, and it
        is how a claim that "the panel never changed" is checked for being a **damage** problem instead of a
        **state** problem.  The cursor sprite itself never appears in a capture, so a move cannot dirty the
        comparison - what it can do is force the surface to redraw, which is exactly the question.
        """
        moved = 0
        for dx, dy in ((px, 0), (-px, 0), (0, px)):
            if self._move_to(int(x) + dx, int(y) + dy):
                moved += 1
        return {"moved": moved, "px": px, "from": [int(x), int(y)]}

    def _move_to(self, x: int, y: int, *, delay: float = 0.04) -> bool:
        """Put the pointer at a frame coordinate, converting for the output that holds it."""
        norm_x, norm_y, _target, reachable = to_norm(self.outputs, int(x), int(y))
        if not reachable:
            return False
        mouseto((norm_x, norm_y), delay=delay)
        return True

    def reveal_at(self, x: int, y: int, *, item_id: str, look: Sequence[int] | None = None,
                  min_new_words: int = 2, control: str | None = None,
                  baseline_frame=None) -> dict[str, Any]:
        """Click at one point, then ask whether the view changed - and whether only a pointer move made it draw.

        This is the reported COSMIC stale-repaint bug: a dropdown (or an applet, or any COSMIC surface) acts
        when clicked but the surface is not redrawn until the pointer moves a few pixels.  `harness.cosmic.repaint`
        holds the bug test; this method only supplies this app's capture, click and pointer-move, and a checker
        for "the thing that should have appeared is on screen".  See that module's docstring for why the order
        is the whole test, and for why a pointer move is not a confound (the cursor never appears in a capture).

        The checker counts **new words** in the region the control should have opened, plus changed boxes
        outside the control's own row band.  Words matter because hover highlight alone changes pixels: a
        dropdown that reveals `Public Wi-Fi / Hidden network / ...` has produced text, and text cannot be
        produced by hovering.  The box matters because an option list this OCR cannot read still draws a
        rectangle where there was none.

        `baseline_frame` is the page as it looked when it was opened.  Comparing against it, rather than
        against the frame taken immediately before this click, is what makes the pre-click guard work: on the
        first sweep a Panel row reported `never revealed` with 0 px changed, because its section was already
        expanded on screen and a self-relative checker cannot see that.  Both numbers are always in the report,
        so a wrong checker is visible instead of silently producing `never revealed`.
        """
        from harness.cosmic.repaint import reveal_after_pointer_move

        region = list(look or self._reveal_look_box(x, y))
        state: dict[str, Any] = {}

        def words_of(frame):
            crop = crop_box(frame, region)
            if crop is None or not crop.size:
                return []
            try:
                return [entry.word for entry in read_words(crop)]
            except OcrUnavailable:
                return []

        if baseline_frame is not None:
            state["base"] = baseline_frame
            state["words_base"] = words_of(baseline_frame)

        def capture(step: str):
            frame, _ = self._shoot(item_id, "verify", f"reveal-{step}")
            if frame is not None and "base" not in state:
                state["base"] = frame
                state["words_base"] = words_of(frame)
            return frame

        def find(frame, stage: str = "after-click"):
            if frame is None or "base" not in state:
                return {"present": False, "note": "no frame to compare against"}
            pixels, boxes = changed(state["base"], frame)
            words = words_of(frame)
            new_words = [word for word in words if word not in state["words_base"]]
            row_band = [x - 240, y - 14, 480, 28]
            drawn = [box for box in boxes
                     if box[2] >= 60 and box[3] >= 40 and not _overlaps(box, row_band)]
            return {"present": bool(len(new_words) >= min_new_words and pixels >= 600) or bool(drawn),
                    "changed_px": pixels,
                    "changed_boxes": boxes,
                    "new_words": new_words[:12],
                    "drawn_boxes": drawn[:3],
                    "look": region,
                    "stage": stage}

        def archive(verdict: str, frames: dict[str, Any]) -> None:
            """Keep the two stage crops when the bug's signature appeared - a drawing bug has to be lookable.

            130 px of difference after a pointer move is an option list, a rotating chevron or a hover
            highlight, and only the frames say which.  Kept for those two verdicts only: the sweep probes a
            dozen controls, and archiving every stage of every one of them is the 54-file bundle again.
            """
            if verdict not in ("stale until pointer move", "suspect: drew only after the move"):
                return
            import cv2

            from harness.gui.driver import scratch_dir

            for stage, array in frames.items():
                crop = crop_box(array, region) if array is not None else None
                if crop is None or not crop.size:
                    continue
                destination = Path(scratch_dir()) / (
                    f"reveal-{stage}-{item_id}-{int(time.time() * 1000)}.png")
                cv2.imwrite(str(destination), crop)
                try:
                    self.artifacts.save_screenshot(item_id, "verify", destination,
                                                   step=f"reveal-{stage}")
                    archived.append(f"reveal-{stage}")
                except Exception as error:  # noqa: BLE001 - losing an artifact must not change a verdict
                    print(f"  [cosmic] could not archive the reveal {stage} crop: {error}", flush=True)

        archived: list[str] = []
        report = reveal_after_pointer_move(
            capture=capture,
            click_at=lambda point: self._click_frame(point[0], point[1],
                                                     note=f"reveal probe at {control or (x, y)}",
                                                     item_id=item_id),
            move_pointer=lambda dx, dy: self._move_to(int(x) + dx, int(y) + dy),
            aim=(x, y),
            find=find,
            region=region,
            dismiss=lambda: key("esc"),
            archive=archive if self.artifacts is not None else None,
        )
        report["control"] = control or f"point {x},{y}"
        report["archived"] = archived
        report["baseline_from_page_entry"] = baseline_frame is not None
        if self.artifacts is not None and item_id:
            self.artifacts.save_detection(item_id, "verify", report, step="reveal")
        print(f"  [cosmic] reveal {report['control']!r}: {report.get('verdict')}"
              f" (after click: {report.get('after_click', {}).get('changed_px')} px, "
              f"{len(report.get('after_click', {}).get('new_words', []))} new words; "
              f"after move: {report.get('after_move', {}).get('changed_px')} px, "
              f"{len(report.get('after_move', {}).get('new_words', []))} new words; "
              f"move-vs-click {report.get('changed_only_after_move_px')} px)", flush=True)
        return report

    @staticmethod
    def _reveal_look_box(x: int, y: int, *, width: int = 720, height: int = 420) -> list[int]:
        """Where a control opened at (x, y) would draw: from the control down and to its left edge."""
        return [max(0, x - 320), y, width, height]

    # ------------------------------------------------------------------- sliders

    def _slider_band(self, label: str, *, item_id: str) -> dict[str, Any]:
        """The row a slider sits on, from the words on it.

        Finding the **row** is OCR's job: these rows are labelled on screen (`Small ... Large`, `100`).  The
        band is deliberately inset from the window's own edge: the first read on 10.17.90.120 cropped to the
        content box and the accent mask caught the Settings window's accent **border** - a hairline vertical
        line, reported as a 3x24 px "handle" at the band's right edge, which is how the first slider attempt
        aimed at a window frame instead of a control.
        """
        frame, _ = self._shoot(item_id, "setup", "slider-page")
        if frame is None or not self.window:
            return {"found": False, "note": "no frame to read the page from", "control": label}
        box = content_box(self.window)
        words = words_in_region(frame, box)
        tokens = (label or "").lower().split()
        band_note = None
        if len(tokens) > 1:
            # A multi-word label has to be read **as a phrase**, or the row it names is guessed.  Measured on
            # the Sound page (24.04, probe run `20261225T012201Z-da3269`): the words `Output`(x 782 y 257, the
            # section heading), `Output`(806 y 299, the slider row), `Output`(806 y 348, the device row) and
            # `volume`(855 y 298) all answer a containment match for `Output volume`, so a "leftmost word wins"
            # anchor would have aimed at the heading.  And the two sliders share the word `volume` - `Output
            # volume 40` at y 298, `Input volume 100` at y 556 - so asking for `Volume` alone gets whichever
            # sits furthest left, the input row, and an "output volume" test written that way would have driven
            # the microphone while reporting success.
            lines = find_phrase(words, label)
            phrase_words: list = []
            if lines:
                phrase_words = [word for word in lines[0]["line"]
                                if any(self._word_matches(word.word, token) for token in tokens)]
            if not phrase_words:
                near = [f"{word.word}@{word.box[0]},{word.box[1]}" for word in words
                        if any(self._word_matches(word.word, token) for token in tokens)][:10]
                return {"found": False, "words": [word.word for word in words][:28], "control": label,
                        "note": (f"no line carries all of {label!r}; the tokens appear at "
                                 f"{', '.join(near) or 'nowhere'} - aiming at one of them alone would aim at "
                                 f"a heading or the wrong row")}
            label_words = [max(phrase_words, key=lambda word: word.box[0])]
        else:
            label_words = [word for word in words if self._word_matches(word.word, label)]
            if len(label_words) > 1:
                # **Two rows carry this word.** Measured on the Sound page (24.04, probe
                # `20261225T012201Z-da3269`): `Amplification` sits at y 440 under the output section and again at
                # y 648 under the input one, and both rows switch.  Picking by x would be a coin toss, because
                # both labels start at the same x.  So: one line wins on x as before, and when the matches are on
                # **different** lines the topmost is taken - the page's sections run output, then input - with
                # the choice written into the report so a test can say which row it actuated, and so a witness
                # can confirm it (the output row writes `amplification_sink`, the input row
                # `amplification_source`).
                lines: list[list] = []
                for word in sorted(label_words, key=lambda item: item.box[1]):
                    if lines and abs(word.box[1] - lines[-1][0].box[1]) < max(10, word.box[3]):
                        lines[-1].append(word)
                    else:
                        lines.append([word])
                if len(lines) > 1:
                    band_note = (f"{len(lines)} lines on this page carry {label!r} "
                                 f"({'; '.join(str(item[0].box[1]) for item in lines)}); the topmost, "
                                 f"y {lines[0][0].box[1]}, is used")
                else:
                    band_note = None
                label_words = [min(lines[0], key=lambda word: abs(word.box[0] - box[0]))]
            else:
                band_note = None
        if not label_words:
            return {"found": False, "words": [word.word for word in words][:28], "control": label,
                    "note": f"no word matching {label!r} was read on this page"}
        anchor = (label_words[0] if len(label_words) == 1
                  else min(label_words, key=lambda word: abs(word.box[0] - box[0])))
        centre_y = anchor.box[1] + anchor.box[3] // 2
        row = [word for word in words
               if abs((word.box[1] + word.box[3] // 2) - centre_y) < max(10, anchor.box[3])]
        height = max(24, min(48, int(anchor.box[3] * 1.8)))
        left = min(word.box[0] for word in row)
        right = box[0] + box[2] - 48
        band = [left, centre_y - height // 2, max(120, right - left), height]
        return {"found": True, "band": band, "control": label, "y": centre_y,
                "note": band_note,
                "row_words": " ".join(word.word for word in sorted(row, key=lambda word: word.box[0]))}

    @staticmethod
    def _word_matches(word: str, label: str) -> bool:
        """Whether an OCR word is this row's label, with the misreads this UI actually produces allowed for.

        Exact matching was wrong on 10.17.90.120 (24.04): the Panel page's size row reads
        `Size smal Large` - the left endpoint loses its final `l` - so `label.lower() in word.lower()`
        found no row and the slider was never probed.  Two-way containment covers that (a word that is a
        prefix of the label, or a label that is a prefix of the word) without letting a two-letter word
        match everything.  A row that cannot be matched is still reported as a locator gap with the page's
        word list, which is what made this diagnosable.
        """
        found = (word or "").lower().strip(".:,")
        wanted = (label or "").lower().strip(".:,")
        if not found or not wanted:
            return False
        if found == wanted:
            return True
        return min(len(found), len(wanted)) >= 4 and (found in wanted or wanted in found)

    def slider_read(self, label: str, *, item_id: str, band: Sequence[int] | None = None,
                    accent: Sequence[int] | None = None, evidence_crop: bool = False) -> dict[str, Any]:
        """What the row's pixels say right now: groove extent, accent fill, and the handle if it can be seen.

        This is the **witness** for a slider move, and the fallback tier of the locator - below the model,
        never above it.  It is kept honest about what it cannot see (`note`, and `handle_rejected` when a
        peak exists but is not disc-shaped).
        """
        frame, _ = self._shoot(item_id, "verify", "slider-read")
        if frame is None:
            return {"found": False, "note": "no frame", "control": label}
        band = list(band or self._slider_band(label, item_id=item_id)["band"])
        track = read_track(frame, band, accent=accent)
        track["control"] = label
        track["band"] = band
        track["found"] = track.get("handle") is not None
        if self.artifacts is not None and item_id:
            self.artifacts.save_detection(item_id, "verify", track, step="slider-track")
            if evidence_crop:
                self._archive_slider(item_id, band, frame, label, "read")
        print(f"  [cosmic] slider {label!r} pixels: handle {track.get('handle')} "
              f"fill {track.get('fill')} groove {track.get('groove')} ratio {track.get('ratio')} "
              f"({track.get('note') or track.get('handle_rejected', 'read')})", flush=True)
        return track

    def slider_value(self, label: str, *, item_id: str, band: Sequence[int] | None = None) -> dict[str, Any]:
        """Read the number a slider row prints, and say how it was read.

        The model first, OCR second.  That order was inverted by measurement, not taste - see the block below:
        on the Sound page's Input row OCR **fuses** the mic icon and the printed `85` into one confidently
        wrong word `385`, while the model reads the same enlarged crop correctly.  What has not changed is why
        the value gets a crop at all: the band is 24 px tall and a digit about 14 of those, the size at which
        this tesseract drops single characters entirely - the Panel page's opacity row printed `2`, then `0`,
        and the row's words came back with no number in them at all (run `20261224T234532Z-a084c7`), which is
        a perception gap presenting itself as a missing value.  A raw crop shown to the model at 1x gives it
        no fairer a chance than the OCR that already failed, so the crop is enlarged 3x first.
        """
        import cv2

        row = band if band else (self._slider_band(label, item_id=item_id).get("band"))
        frame, _ = self._shoot(item_id, "verify", "slider-value")
        report: dict[str, Any] = {"control": label, "band": list(row) if row else None,
                                  "value": None, "by": None}
        if frame is None or not row:
            report["note"] = "no frame or no row to read the value from"
            return report

        try:
            words = words_in_region(frame, row)
        except OcrUnavailable as error:
            words = []
            report["ocr_error"] = str(error)
        digits = [word.word for word in words if word.word.strip().isdigit()]
        digit_confs = [word.conf for word in words if word.word.strip().isdigit()]
        report["words"] = [word.word for word in words]
        report["digit_words"] = digits
        # The **model first**, OCR second - and not by taste.  The order used to be the other way (this is
        # text, and text is OCR's job), and the Sound page's Input row inverted it with a measurement
        # (2026-12-25, bundle `20261225T063127Z-0212b7`): the row printed `85` next to its microphone icon,
        # and OCR **fused** icon and number into one word `385` - the mic icon OCR'd as `&` at x 1125, the
        # fused word box starting at x 1147 just left of the track at x 1185 - at conf 70.1 in one capture
        # and above the 80 confidence gate in another, so the gate fixed the low case and lost the high one
        # (sound-vol8.log: `value 385 read by OCR` still, and the test skipped on its re-read too).  Shown the
        # same enlarged crop through the same call, the model answered `ANSWER: 85`: "the number displayed
        # next to the microphone icon".  The difference is not confidence - it is that OCR does not segment
        # an icon away from a number and the model does.  Every printed number the model has been asked about
        # on these rows (85, 100, 150, 0, 50) it has read correctly, and a wrong number here is worse than a
        # missing one: it aims presses (a phantom 385 drove a whole independence direction in vol6).
        crop = crop_box(frame, row)
        if crop is not None and crop.size:
            crop = cv2.resize(crop, (crop.shape[1] * 3, crop.shape[0] * 3), interpolation=cv2.INTER_CUBIC)
            path = Path(scratch_dir()) / f"slider-value-{label}-{int(time.time() * 1000)}.png".replace(" ", "_")
            cv2.imwrite(str(path), crop)
            raw, _detection = ask_about_sheet(
                str(path),
                "This is one row of a settings page, enlarged: a label, an icon, a printed number, and a "
                "slider with a round handle. The icon or its parts can look like characters - do NOT answer "
                "with a digit that is part of an icon; the value is plain printed text, usually right next to "
                "the icon. Read the number that is printed between the label and the slider. Reply in two "
                "parts: one short sentence of reasoning, then a final line exactly `ANSWER: <number>`, or "
                "`ANSWER: NONE` if no such number is printed.",
                artifacts=self.artifacts, item_id=item_id, phase="verify", step="slider-value",
                # One path, in one slot.  Handing the same file as both `active` and `annotated` looks harmless and
                # is not: `save_screenshot` **moves** its source, so the first slot took the crop into the bundle and
                # the second reported `[artifacts] SoM annotation missing` (measured on 10.17.91.235, probe run
                # 20261224T235609Z).  This is the image the model was shown, so it belongs in the annotation slot.
                extra={"band": list(row), "control": label, "marks": "none - the question is what number is "
                                                                    "printed, not which mark holds it",
                       "ocr_words": report["words"], "scale": 3})
            answers = re.findall(r"answer\s*:?\s*(-?\d{1,3})\b", (raw or "").lower())
            if answers:
                # The **last** number in the reply, because the required shape is one sentence of reasoning and
                # then `ANSWER: <number>`: a stray digit in the reasoning ("the number has two digits") must not
                # become the value, and only the final line is the answer.
                report.update({"value": int(answers[-1]), "by": "model", "raw": raw})
                print(f"  [cosmic] slider {label!r} value {report['value']} read by the model "
                      f"(OCR row words {report['words']!r})", flush=True)
                return report
            report["raw"] = raw
            report["model_note"] = f"the model read no number (reply {str(raw)[:120]!r})"
        else:
            report["model_note"] = "the row could not be cropped to ask the model"

        # OCR is now the fallback tier, with every old refusal kept: a single digit word only, at a confidence
        # worth believing, and several different numbers on a row still going unanswered.  It reads fine where
        # there is no icon to fuse with (`Output volume`'s 37 read clean while the neighbouring Input row
        # fused its mic icon into `385`) - it is just no longer trusted first, because when it fuses it is
        # confidently wrong, and confidence cannot tell the two cases apart.
        if len(set(digits)) == 1 and digit_confs and min(digit_confs) >= OCR_DIGIT_CONF:
            report.update({"value": int(digits[0]), "by": "ocr"})
            report["note"] = f"{report.get('model_note', 'no model call')}; value taken from the OCR fallback " \
                             f"(single digit word at conf {min(digit_confs):.1f})"
            print(f"  [cosmic] slider {label!r} value {report['value']} read by OCR as fallback "
                  f"(row words {report['words']!r})", flush=True)
            return report
        if digits:
            report["note"] = f"{report.get('model_note', 'no model call')}; OCR saw numbers " \
                             f"({sorted(set(digits))}) but none can be trusted as the value"
        else:
            report["note"] = f"{report.get('model_note', 'no model call')}; OCR saw no digits either"
        print(f"  [cosmic] slider {label!r}: no value read - {report['note']}", flush=True)
        return report

    def press_slider_fraction(self, label: str, fraction: float, *, item_id: str,
                              band: Sequence[int] | None = None) -> dict[str, Any]:
        """Press a slider at `fraction` (0..1) of its **pixel-measured** track, reading the row either side.

        This exists for rows `set_slider_value` cannot aim at, and the Balance row is one: it prints **no number**
        (probe `probes/sound_rows.py --balance`, `~/logs/sound-bal1.log`, 2026-12-25 - the enlarged crop answered
        `ANSWER: NONE`, and the row's words are `Balance Left … Right`), so there is no target to aim and no scale
        to aim it with.  The only honest aim is a fraction of the track the fill and groove themselves measure,
        and that is what the probe drove successfully: fractions 0.3 / 0.7 / 0.5 landed ratios 0.293 / 0.689 /
        0.491 on a track it measured at [1187, 390, 167, 24].

        The no-blind-aiming rule carries over unchanged: the press is attempted only when the track is
        **complete** - fill adjacent to groove, the join measured to matter because pressing a fill-only span
        lands on pixels outside the track.  A refusal returns the pixel report with the reason: that is a
        reading gap, and callers must report it as one.
        """
        report: dict[str, Any] = {"control": label, "fraction": round(float(fraction), 3)}
        if band is None:
            found = self._slider_band(label, item_id=f"{item_id}.band")
            if not found.get("found"):
                report.update({"found": False, "note": f"the row band was not found: {found.get('note')}",
                               "words": found.get("words")})
                return report
            band = found["band"]
        report["band"] = list(band)
        before = self.slider_read(label, item_id=f"{item_id}.pixels-before", band=band)
        report["before"] = before
        span, centre_y = before.get("track"), band[1] + band[3] // 2
        if not span or not before.get("track_complete"):
            report.update({"found": False,
                           "note": f"the track is not complete, so no fraction of it can be pressed: fill "
                                   f"{before.get('fill')} groove {before.get('groove')} "
                                   f"{before.get('track_note') or before.get('ratio_note') or ''}"})
            return report
        aim = [int(span[0] + min(1.0, max(0.0, float(fraction))) * span[2]), centre_y]
        clicked = self._click_frame(*aim, note=f"{label} at {fraction} of its track", item_id=f"{item_id}.press")
        after = self.slider_read(label, item_id=f"{item_id}.pixels-after", band=band)
        report.update({"found": True, "aim": aim, "reachable": clicked.get("reachable"), "after": after,
                       "disc_x": [(before.get("handle") or {}).get("x"), (after.get("handle") or {}).get("x")],
                       "ratio": [before.get("ratio"), after.get("ratio")]})
        print(f"  [cosmic] slider {label!r} pressed at {aim} (fraction {report['fraction']}): disc "
              f"{report['disc_x'][0]} -> {report['disc_x'][1]}, ratio {report['ratio'][0]} -> "
              f"{report['ratio'][1]}", flush=True)
        return report

    def slider_row(self, label: str, *, item_id: str) -> dict[str, Any]:
        """The row a slider sits on **and** the number it prints, in one call.

        Tests call this instead of pairing `_slider_band` and `slider_value` themselves: the pair has to be read
        in that order and re-read after anything moves, and a test that keeps a stale band aims at yesterday's
        row.  `found: False` carries the locator's reason and the words it did see, which is what a skip message
        needs to be actionable.
        """
        band = self._slider_band(label, item_id=item_id)
        if not band.get("found"):
            return {"found": False, "note": band.get("note"), "words": band.get("words"), "control": label}
        value = self.slider_value(label, item_id=f"{item_id}.value", band=band["band"])
        # `band_note` stays separate from `note`: the first is the locator saying something the reviewer should
        # know even on a success - that two rows carry this label and one was chosen - and the second is the
        # number read failing.  Folding them together would hide the ambiguity behind a clean reading.
        return {"found": True, "control": label, "band": band["band"], "y": band.get("y"),
                "row_words": band.get("row_words"), "value": value.get("value"), "by": value.get("by"),
                "note": value.get("note"), "band_note": band.get("note")}

    def set_slider_value(self, label: str, *, target: int, item_id: str,
                         band: Sequence[int] | None = None, max_steps: int = 6,
                         scale: Sequence[float] | None = None,
                         methods: Sequence[str] = ("drag",)) -> dict[str, Any]:
        """Bring a slider's printed value to `target`, re-reading after every move.

        Aiming at a **number** rather than at a distance is the only honest way to set these rows, because
        nothing on the row states its range: `Background opacity` shows a bare `2` with no minimum, maximum or
        tick labels anywhere, so "drag 120 px left" is a guess about pixels that happen to be near the handle.

        Two tiers, in the order the control's own behaviour earns:

        * **press where the value belongs**, when `scale` names the range the row prints (`(0, 100)` for the
          opacity row, measured: the untouched box draws `100` with the disc at the track's right end, and the
          store holds `0.46` while the row reads `46`).  This works because these controls **jump the value to
          where the press lands** - measured twice on 2026-12-24, once when a click 40 px from the disc moved
          it 46 px, once when a restore press aimed at the groove's middle took a row sitting at `4` to about
          `50` before its drag had even begun.
        * **proportional drags**, re-read after each, when no range is known or the press did not land.  The
          gain is halved on overshoot, and a value that cycles is stopped rather than nudged forever: the
          first proportional-only restore ping-ponged `46 -> 4 -> 46` through all six steps for exactly the
          jump-on-press reason above.

        Refuses to aim blind: if the value cannot be read, the row is left where it is with the reason in the
        report.
        """
        band_row = band if band else (self._slider_band(label, item_id=item_id).get("band"))
        report: dict[str, Any] = {"control": label, "target": int(target), "steps": [],
                                  "value": None, "reached": False}
        seen: list[int] = []
        multiplier = 2.2
        if not band_row:
            report["note"] = "the row could not be read, so it cannot be aimed at a value"
            return report
        if scale and len(scale) == 2:
            # One press at the position the range implies.  The track comes from the row's own pixels, not from
            # the band: the band is where the words are, and a slider does not start at its label.
            track = self.slider_read(label, item_id=f"{item_id}.press-track", band=band_row)
            span = track.get("track") or track.get("groove")
            # A press is aimed at `left + fraction * width`, so it is only worth one actuation when **both ends**
            # of the control were seen.  A span made of the accent fill alone has the handle at its right end and
            # is narrower than the control, and pressing by that span's width is how the input row came to be at
            # 48 when 80 was aimed (24.04, 2026-12-25): the "track" was a 587 px union of a 3 px grey speck and a
            # 220 px fill.  Refusing here is not a failure - the drag tier below needs no track at all.
            if span and span[2] > 0 and track.get("track_complete"):
                low, high = float(scale[0]), float(scale[1])
                fraction = (int(target) - low) / (high - low) if high != low else 0.0
                press_x = int(span[0] + max(0.0, min(1.0, fraction)) * span[2])
                press_y = int(band_row[1] + band_row[3] // 2)
                self._click_frame(press_x, press_y, note=f"pressing the {label} groove at the {target} position",
                                  item_id=f"{item_id}.press")
                time.sleep(0.6)
                landed = self.slider_value(label, item_id=f"{item_id}.press-read", band=band_row)
                report["steps"].append({"press_at": [press_x, press_y], "value": landed.get("value"),
                                        "by": landed.get("by"), "track": span, "scale": list(scale)})
                if landed.get("value") is not None:
                    report["value"] = landed["value"]
                    if landed["value"] == int(target):
                        report["reached"] = True
                        print(f"  [cosmic] slider {label!r} at the target {target} with one press at "
                              f"{[press_x, press_y]}", flush=True)
                        return report
                    print(f"  [cosmic] slider {label!r}: the press at {[press_x, press_y]} landed on "
                          f"{landed['value']}, wanted {target} - falling back to drags", flush=True)
                else:
                    print(f"  [cosmic] slider {label!r}: the press could not be read back - falling back "
                          f"to drags", flush=True)
            else:
                report["note"] = ("the press cannot be aimed: "
                                  + ("no span was measured. " if not (span and span[2] > 0)
                                     else "the span is not both ends of one control - "
                                          + str(track.get("ratio_note") or track.get("track_note")) + ". ")
                                  + str(track.get("note")))
        for step in range(max_steps + 1):
            current = self.slider_value(label, item_id=f"{item_id}.aim{step}", band=band_row)
            report["value"] = current.get("value")
            report["steps"].append({"step": step, "value": current.get("value"), "by": current.get("by")})
            if current.get("value") is None:
                report["note"] = (f"the value cannot be read ({current.get('note') or 'no answer'}), so "
                                  f"aiming would be blind - stopping")
                return report
            if current["value"] == int(target):
                report["reached"] = True
                print(f"  [cosmic] slider {label!r} at the target {target} after {step} step(s)", flush=True)
                return report
            if step == max_steps:
                break
            distance = int(target) - current["value"]
            width = int(band_row[2]) if len(band_row) > 2 else 220
            # Proportional, clamped to the groove.  The 2.2 px-per-unit figure is a guess about the range and is
            # treated as one: when a step overshoots the target, the multiplier is halved and the next step is
            # smaller, which is what a proportional controller does when its gain is wrong.  Without that,
            # aiming at `0` from `4` with this control oscillates indefinitely - measured on 10.17.90.120 on
            # 2026-12-24, where the restore ping-ponged `46 -> 4 -> 46 -> 4` for all six steps.  The reason is
            # in the drag itself: `slide`'s button-down lands wherever the handle was located, and on this
            # control **a press jumps the value to the press point** (the run took a row at `4` to about `50`
            # before the drag even started, because the handle pick said the groove's middle).  A wrong pick is
            # therefore not a small error here - it sets the value, and the drag is measured from there.
            if seen and current["value"] in seen[:-1]:
                report["note"] = (f"the value is cycling ({sorted(set(seen))}) without reaching {target}, so "
                                  f"each press is landing somewhere other than the handle - stopping")
                return report
            if report["steps"] and len(report["steps"]) >= 2:
                previous = report["steps"][-2].get("value")
                if previous is not None and (int(target) - previous) * distance < 0:
                    multiplier /= 2.0
            seen.append(current["value"])
            dx = max(-width, min(width, int(distance * multiplier))) or (12 if distance > 0 else -12)
            moved = self.slide(label, dx=dx, item_id=f"{item_id}.step{step}", methods=methods)
            again = self._slider_band(label, item_id=f"{item_id}.step{step}-band")
            if again.get("found"):
                band_row = again["band"]
            time.sleep(0.4)
            report["steps"][-1].update({"dx": dx, "worked": moved.get("worked")})
        report["note"] = (f"stopped at {report['value']!r}, wanted {target}, after {max_steps} step(s) - "
                          f"the row's range and step size are unknown to this harness")
        print(f"  [cosmic] slider {label!r}: {report['note']}", flush=True)
        return report

    def slide(self, label: str, *, dx: int, item_id: str,
              methods: Sequence[str] = ("keyboard", "groove-click", "drag"),
              arrow_steps: int = 3, aim: Sequence[int] | None = None,
              click_to_focus: bool = True) -> dict[str, Any]:
        """Move a slider's value: the handle is aimed at by the model, and every method is scored by effect.

        Who does what, in the order that has earned its place:

        * **OCR finds the row** (`_slider_band`) - these rows carry words;
        * **the multimodal model finds the handle** - it is asked, over a colour+shape-marked sheet, for the
          mark on the circle at the middle of the slider's track.  A slider handle is precisely the kind of
          affordance that has no name to OCR, and the measured rule from the locator work is that a pick is
          proven by what its click does near the aim, not by how well it matched a box;
        * **the pixel read of the groove is the fallback tier** below the model (used when the endpoint is
          down or the model cannot pick) and the **witness** for whether anything moved;
        * **three input methods, none assumed to work**, tried at whatever aim is current: `keyboard`
          (click to focus, then `left` / `right` - step-precise, no geometry needed), `groove-click` (does a
          click jump the value to that point?) and `drag` (button down, stepped motion, button up - the verb
          that has never been proven on these boxes).

        `verify` here is the whole attempt: it acts, then measures the handle's displacement.  That is the
        stop condition, so an aim that is wrong gets excluded and the question asked again - the check / test
        / re-check loop, not a single guess.
        """
        from harness.gui.slider import compare_tracks, find_handle

        row = self._slider_band(label, item_id=item_id)
        if not row.get("found"):
            return {"worked": None, "attempts": [], "control": label,
                    "note": row.get("note") or "the row could not be read"}
        band = list(row["band"])
        state: dict[str, Any] = {"accent": None, "attempts": [], "worked": None,
                                 "screen": [], "band": band}

        def read(reading_band=None):
            frame, _ = self._shoot(item_id, "verify", "slider-read")
            if frame is None:
                return None, {}
            return frame, read_track(frame, reading_band or band, accent=state["accent"])

        def after_read():
            """Read the row again where it is **now**.

            A slider's row can move under the band it was found in - a panel size change reflows the page -
            and reusing the old band is how a drag came back reporting `handle dx None`: both sides of the
            comparison were cropped from the wrong place, so the answer was unknowable rather than negative.
            The row is re-located by its words and the drift is recorded.
            """
            current = self._slider_band(label, item_id=item_id)
            if current.get("found") and current["band"] != band:
                state.setdefault("band_drift_px", []).append(abs(current["band"][1] - band[1]))
                return read(current["band"])
            return read()

        def attempt_at(x: int, y: int) -> tuple[bool, dict[str, Any]]:
            """Every input method at this aim, in cost order, each scored by the measured displacement."""
            for method in methods:
                before_frame, before = read()
                if before.get("accent") and state["accent"] is None:
                    state["accent"] = before["accent"]
                    _f, before = read()
                click_delta: dict[str, Any] = {}
                if method == "keyboard":
                    # **A click on a slider is not a neutral focus action - it sets the value.**  Measured on
                    # 10.17.90.120: three `right` presses produced a handle 46 px to the *left* and wrote
                    # `size=S`, because the click that was supposed to merely focus the handle landed on the
                    # groove and jumped the value there first.  So the keyboard attempt reads the row twice:
                    # once after the click and once after the arrows, and reports both.  Only the arrow
                    # displacement can prove the keyboard method works; the click's is a separate finding
                    # (the control jumps to a click, which is normal and worth knowing).
                    if click_to_focus:
                        self._click_frame(int(x), int(y), note=f"focusing the {label} slider handle",
                                          item_id=item_id)
                        time.sleep(0.6)
                        _post_frame, post_click = after_read()
                        if post_click.get("handle"):
                            click_delta = compare_tracks(before, post_click)
                            before = post_click
                    for _ in range(abs(arrow_steps)):
                        key("right" if dx > 0 else "left")
                        time.sleep(0.15)
                elif method == "groove-click":
                    target_x = int(x) + int(dx)
                    self._click_frame(target_x, int(y),
                                      note=f"clicking the {label} groove at x={target_x}", item_id=item_id)
                elif method == "drag":
                    start, stop, output = self._drag_pair((int(x), int(y)), (int(x) + int(dx), int(y)))
                    if start is None:
                        state["attempts"].append({"method": method, "aim": [int(x), int(y)],
                                                  "moved": False, "note": "drag points off an enabled output"})
                        continue
                    drag_and_drop(start, [stop], width=int(getattr(output, "width", 1920) or 1920),
                                  height=int(getattr(output, "height", 1080) or 1080))
                else:
                    continue
                time.sleep(1.0)
                after_frame, after = after_read()
                delta = compare_tracks(before, after)
                if click_delta:
                    delta["focus_click_dx"] = click_delta.get("dx")
                    delta["focus_click_fill_delta_px"] = click_delta.get("fill_px_delta")
                delta.update({"method": method, "aim": [int(x), int(y)]})
                if after_frame is not None and before_frame is not None:
                    pixels, boxes = changed(before_frame, after_frame)
                    delta["frame_changed_px"] = pixels
                    delta["frame_changed_boxes"] = boxes[:3]
                    state["screen"] = [pixels, boxes[:3]]
                state["attempts"].append(delta)
                print(f"  [cosmic] slider {label!r} at aim ({x}, {y}) via {method}: handle dx "
                      f"{delta.get('dx')} from the action (moved={delta.get('moved')}), fill "
                      f"{delta.get('fill_px_delta')} px"
                      + (f"; the focus click alone moved it {delta.get('focus_click_dx')} px"
                         if "focus_click_dx" in delta else "")
                      + f", frame {delta.get('frame_changed_px')} px", flush=True)
                if delta.get("moved"):
                    state["worked"] = method
                    self._archive_slider(item_id, band, after_frame, label, method)
                    return True, delta
            return False, {"attempts": state["attempts"][-len(methods):]}

        frame, shot = self._shoot(item_id, "verify", "slider-page", evidence=True)
        # `locate` keeps the frame it marked up, and it wants a path: `_shoot` returns the capture record,
        # whose `path` is the scratch file it was written to.  Passing the record itself raised TypeError
        # inside `preserve_capture`, which is what killed the first model-led slider run.  Marked as
        # evidence because this is the frame the model was shown - a locator verdict should be reviewable
        # against what the model actually saw.
        path = getattr(shot, "path", "") or ""
        fallback: list[tuple[str, int, int]] = []
        if aim:
            fallback.append(("caller-supplied aim", int(aim[0]), int(aim[1])))
        if frame is not None:
            pixel_track = read_track(frame, band)
            handle = find_handle(pixel_track)
            if handle:
                fallback.append(("accent-track read", handle[0], handle[1]))
            region = [band[0], band[1] - 12, band[2], band[3] + 24]
            found = locate(
                frame, path or "",
                f"the small filled circle that is the handle of the {label} slider, sitting on its "
                "thin horizontal track",
                region=region,
                verify=attempt_at,
                fallback=fallback,
                artifacts=self.artifacts,
                item_id=item_id,
                phase="verify",
                step="slider-handle",
                extra_context=(f"The row reads: {row['row_words']}. The control being sought is a disc on a "
                               "horizontal groove, at the end of the coloured (filled) part of that groove; "
                               "aim at the centre of the disc, not at the words beside it, and not at the "
                               "coloured line that frames the window.\n"),
            )
        else:
            found = {"aim": None, "rounds": [], "note": "no frame to mark up"}

        return {"worked": state["worked"], "attempts": state["attempts"], "control": label,
                "aim": found.get("aim"), "location": {k: found.get(k) for k in
                                                      ("source", "rounds", "note", "marks")},
                "band": band, "screen": state["screen"]}

    def focus_slider(self, label: str, *, item_id: str) -> dict[str, Any]:
        """Put the keyboard focus on a slider's handle **without changing its value**.

        An aim is accepted only if clicking it leaves the value where it was: a click on the groove sets the
        value (measured on 10.17.90.120 - the click alone moved the handle and wrote `size=S`), so "the click
        did nothing" is exactly the evidence that the aim is on the disc and not beside it.  That makes the
        model-led search self-checking: a wrong pick changes the value, gets excluded, and the question is
        asked again - and the value has to be put back afterwards, which the caller does.
        """
        from harness.gui.slider import compare_tracks, find_handle

        row = self._slider_band(label, item_id=item_id)
        if not row.get("found"):
            return {"focused": False, "attempts": [], "control": label,
                    "note": row.get("note") or "the row could not be read"}
        band = list(row["band"])
        state: dict[str, Any] = {"accent": None, "attempts": []}

        def read():
            frame, _ = self._shoot(item_id, "verify", "slider-read")
            if frame is None:
                return None, {}
            return frame, read_track(frame, band, accent=state["accent"])

        def try_aim(x: int, y: int) -> tuple[bool, dict[str, Any]]:
            """Accepted only if the click leaves the value where it is - see `focus_slider`'s docstring."""
            before_frame, before = read()
            if before.get("accent") and state["accent"] is None:
                state["accent"] = before["accent"]
                _f, before = read()
            self._click_frame(int(x), int(y), note=f"focusing the {label} slider handle", item_id=item_id)
            time.sleep(0.6)
            after_frame, after = read()
            delta = compare_tracks(before, after)
            delta.update({"method": "focus-click", "aim": [int(x), int(y)]})
            stayed_put = bool(before.get("handle")) and bool(after.get("handle")) and abs(delta.get("dx") or 0) <= 6
            delta["stayed_put"] = stayed_put
            state["attempts"].append(delta)
            print(f"  [cosmic] focus attempt on {label!r} at ({x}, {y}): the click moved the handle "
                  f"{delta.get('dx')} px -> {'on the handle' if stayed_put else 'beside it, value changed'}",
                  flush=True)
            return stayed_put, delta

        frame, shot = self._shoot(item_id, "verify", "slider-page", evidence=True)
        path = getattr(shot, "path", "") or ""
        fallback: list[tuple[str, int, int]] = []
        if frame is not None:
            pixel_track = read_track(frame, band)
            handle = find_handle(pixel_track)
            if handle:
                fallback.append(("accent-track read", handle[0], handle[1]))
            found = locate(
                frame, path,
                f"the small filled circle that is the handle of the {label} slider, on its horizontal groove",
                region=[band[0], band[1] - 12, band[2], band[3] + 24],
                verify=try_aim,
                fallback=fallback,
                artifacts=self.artifacts,
                item_id=item_id,
                phase="verify",
                step="slider-focus",
                extra_context=(f"The row reads: {row['row_words']}. The aim must be the disc itself - the "
                               "round knob sitting on the groove - not the groove beside it and not the "
                               "words. Clicking the disc must not change the value.\n"),
            )
        else:
            found = {"aim": None, "rounds": []}
        accepted = any(attempt.get("stayed_put") for attempt in state["attempts"])
        return {"focused": accepted, "aim": found.get("aim"), "attempts": state["attempts"],
                "control": label, "band": band,
                "location": {key: found.get(key) for key in ("source", "rounds", "note")}}

    def _drag_pair(self, start: tuple[int, int], end: tuple[int, int]):
        """The two `mouseto` pairs a drag needs, converted through the output that holds them."""
        start_norm, end_norm, output = None, None, None
        for point, which in ((start, "start"), (end, "end")):
            norm_x, norm_y, found_output, reachable = to_norm(self.outputs, int(point[0]), int(point[1]))
            if not reachable:
                return None, None, None
            output = output or found_output
            if which == "start":
                start_norm = (norm_x, norm_y)
            else:
                end_norm = (norm_x, norm_y)
        return start_norm, end_norm, output

    def _archive_slider(self, item_id: str, band: Sequence[int], frame, label: str, method: str) -> None:
        """Keep the row after the move that worked: a slider verdict is a picture of a disc in a place."""
        import cv2

        if self.artifacts is None or frame is None:
            return
        crop = crop_box(frame, band)
        if crop is None or not crop.size:
            return
        destination = Path(scratch_dir()) / f"slider-after-{method}-{label}-{int(time.time() * 1000)}.png"
        cv2.imwrite(str(destination), crop)
        try:
            self.artifacts.save_screenshot(item_id, "verify", destination, step=f"slider-after-{method}")
        except Exception as error:  # noqa: BLE001 - losing an artifact must not change a verdict
            print(f"  [cosmic] could not archive the slider after-frame: {error}", flush=True)

    def reveal_row(self, label: str, *, item_id: str,
                   min_new_words: int = 2) -> WorkflowResult:
        """Run the stale-repaint probe on a labelled row, aiming at its value / chevron end.

        Settings' selection rows read `Label  value  >`; the affordance is at the right end, so that is where
        the probe clicks.  A row that cannot be read is reported as a locator gap, never as a product finding.
        """
        found = self._find_row(label, item_id=item_id)
        if not found:
            return WorkflowResult(False, item_id,
                                  f"the row {label!r} was not readable, so it cannot be probed",
                                  {"control": label, "verdict": "row not readable"})
        _frame, _box, row = found
        rightmost = max(row, key=lambda word: word.box[0] + word.box[2])
        aim_x = rightmost.box[0] + rightmost.box[2] + 12
        aim_y = rightmost.box[1] + rightmost.box[3] // 2
        report = self.reveal_at(aim_x, aim_y, item_id=item_id, control=label,
                                min_new_words=min_new_words)
        acted = report.get("verdict") in ("revealed by the click", "stale until pointer move")
        return WorkflowResult(acted, item_id, f"{label!r} at x={aim_x}: {report.get('verdict')}", report)

    def type_into(self, control: str, text: str, *, item_id: str, submit: str = "enter",
                  clear: bool = True, value: str | None = None) -> WorkflowResult:
        """Click a text field, replace its contents, and commit it however the caller says.

        Used by the hostname item, where there is no control to toggle: the value is typed.  `clear`
        selects all first (Ctrl+A), because COSMIC's text fields put the caret at the end and a bare
        type would append - a hostname of `box-test` instead of `test`.  `submit` is `enter`, `tab`,
        `blur` or `none`.  `value` is the text the field holds now, when the caller knows it from an
        out-of-band source.

        Measured on 10.17.90.120 (24.04, 2026-12-22), which is what shaped this verb:

        * the About page reads `Device name pop-os`, with the **value to the right of the label**, and
          OCR sees the label as `pevice name` - a phrase search for `Device name` matches only the word
          `name`, in a 35x7 box.  Aiming at that label put the click outside the entry, and the Enter
          that followed *navigated* to another page;
        * so the aim prefers a word on the page that **matches `value`**: the hostname is known from
          `hostnamectl --static`, and a known string is a far better anchor than a label this renderer
          reads wrong.  With the value as the anchor, the row's own OCR becomes a check instead of a
          guess - `row_text_after_typing` should contain what was typed;
        * `row_pixels_after_typing` is the fallback witness that the field took the text, since 7 px
          text is not always legible.  Without either, a red hostname assertion cannot say whether the
          product refused the change or the click never reached the entry.
        """
        if not self.window:
            opened = self.open_settings(item_id=item_id)
            if not opened.success:
                return opened
        if submit not in ("enter", "tab", "blur", "none"):
            return WorkflowResult(False, item_id, f"unknown submit mode {submit!r}")
        frame, _ = self._shoot(item_id, "setup", "field-before")
        if frame is None:
            return WorkflowResult(False, item_id, "no frame to read the field from")
        box = content_box(self.window)
        try:
            region = words_in_region(frame, box)
        except OcrUnavailable as error:
            return WorkflowResult(False, item_id, str(error))
        line = find_phrase(region, control, region=box)
        if not line:
            return WorkflowResult(False, item_id, f"label {control!r} not readable",
                                  {"control": control, "located": False,
                                   "sample": " ".join(item.word for item in region[:60])})
        entry = self._field_aim(line[0], region, box, value)
        aim = entry["aim"]
        band = entry["band"]
        aim_note = entry["note"]
        clicked = self._click_frame(*aim, note=f"field: {aim_note}", item_id=item_id)
        if clear:
            send_keys("keydown leftctrl")
            key("a")
            send_keys("keyup leftctrl")
            time.sleep(0.3)
        type_text(text, delay=0.07)
        time.sleep(0.8)
        typed, _ = self._shoot(item_id, "action", "field-typed")
        row_text = ocr_line(typed, band) if typed is not None else ""
        row_pixels = changed(_crop(frame, band), _crop(typed, band))[0] if typed is not None else 0
        first_word = text.lower().split()[0] if text.split() else text.lower()
        # Two witnesses, because OCR of 7 px-tall UI text is not reliable enough to be the only one:
        # the row must either read the typed text or have changed a lot inside itself.  Measured on the
        # 24.04 About page: typing changed 3127 px in the row's band while the OCR of that band was
        # garbled, so pixels carry the claim there and text carries it where it is legible.
        shows_value = first_word in row_text.lower() or row_pixels > 800
        if submit == "enter":
            key("enter")
        elif submit == "tab":
            key("tab")
        elif submit == "blur":
            self._click_frame(box[0] + box[2] - 24, box[1] + box[3] - 12,
                              note="blur: click an empty corner of the page", item_id=item_id)
        time.sleep(SETTLE["control"])
        after, _ = self._shoot(item_id, "verify", "field-after")
        pixels = changed(frame, after)[0] if after is not None else 0
        report = {"control": control, "located": True, "ocr_line": line[0]["line_words"],
                  "aim": list(aim), "aim_on": aim_note, "anchor_word": entry.get("anchor_word"),
                  "known_value": value, "row_band": list(band), "click": clicked,
                  "typed": text, "submitted": submit, "row_text_after_typing": row_text,
                  "row_pixels_after_typing": row_pixels,
                  "field_shows_value": shows_value, "changed_pixels": pixels,
                  "note": "field_shows_value separates 'the click missed the entry' from 'the product "
                          "refused the change' - without it a red hostname assertion blames the wrong "
                          "party"}
        if self.artifacts is not None:
            self.artifacts.save_detection(item_id, "verify", report, step="typed")
        return WorkflowResult(shows_value, item_id,
                              f"typed {text!r} for {control!r}: row changed {row_pixels} px and reads "
                              f"{row_text[:60]!r}, {pixels} px changed overall", report)

    @staticmethod
    def _field_aim(match: dict, region: Sequence[Any], box: Sequence[int],
                   value: str | None = None) -> dict[str, Any]:
        """Where to click to get a caret in a field, and the row to OCR afterwards.

        Preference order, all measured on the 24.04 About page:

        1. a word that **reads as the field's current value**, when the caller knows it - `hostnamectl
           --static` says `pop-os`, and OCR finds `pop-os` on that page even though it misreads the
           label as `pevice name`.  A known string is the strongest anchor available;
        2. the right-most word on the label's line, which is where COSMIC draws the value;
        3. a point past the end of the label, inside the same row.

        The row band is that word's line, kept to the label's own height plus a little, because a taller
        band picks up the row above or below and the OCR then reports somebody else's text - which is
        exactly what a 40 px band did on the first run of this verb.
        """
        first = match["first"]
        line = match["line"] or [first]
        right = box[0] + box[2]

        def band_for(anchor) -> list[int]:
            row = [item for item in region
                   if abs((item.box[1] + item.box[3] // 2) - (anchor.box[1] + anchor.box[3] // 2)) <= 12]
            left = min([item.box[0] for item in row] + [anchor.box[0]])
            return [left, anchor.box[1] - 8, max(240, right - left), max(26, anchor.box[3] + 16)]

        wanted = (value or "").strip().lower()
        if wanted:
            same_line = [item for item in line if wanted in item.word.lower()]
            near = [item for item in region if wanted in item.word.lower()
                    and abs((item.box[1] + item.box[3] // 2)
                            - (first.box[1] + first.box[3] // 2)) <= 14]
            for found, note in ((same_line, "the field's current value on the label's line"),
                                (near, f"the value {value!r} on the label's row")):
                if found:
                    anchor = max(found, key=lambda item: item.box[0])
                    return {"aim": anchor.center, "band": band_for(anchor), "note": note,
                            "anchor_word": anchor.word}
        value_word = max(line, key=lambda item: item.box[0] + item.box[2])
        if value_word is not first and value_word.box[0] > first.box[0] + first.box[2]:
            return {"aim": value_word.center, "band": band_for(value_word),
                    "note": f"value {value_word.word!r} beside {first.word!r}",
                    "anchor_word": value_word.word}
        aim = [min(right - 24, first.box[0] + first.box[2] + 120),
               first.box[1] + first.box[3] // 2]
        return {"aim": aim, "band": band_for(first),
                "note": f"past the end of {first.word!r}, inside the row", "anchor_word": None}

    def drag(self, start: Sequence[int], end: Sequence[int], *, item_id: str,
             settle: float = 1.5) -> dict[str, Any]:
        """Drag between two frame points, both converted through the same output.

        **Proven on 2026-12-24 on 10.17.90.120**, by the one control whose claim is a drag: the Displays
        page's arrangement tile.  The model picked `[1184, 357]`, the release was `[925, 357]`, and the
        compositor's arrangement went `HDMI-A-1 (0,0) / eDP-1 (1920,0)` ->
        `HDMI-A-1 (1920,0) / eDP-1 (0,0)` (probe run `20261224T204714Z-7799a9`, witnessed by two reads of
        `cosmic-randr list`).  Until then this verb had never been witnessed and every item that needs it
        - display rearrangement, panel auto-hide reveals, slider drags - had been skipped for that reason.
        It is still scored by its **effect**, never by the fact that input was sent: see
        `tests/cosmic-settings/test_display_rearrange.py`, which asks for the aim by what dragging it does
        to the arrangement.  The conversion rule is the same as for clicks - both endpoints must be on one
        output, and if they are not, no input is sent.
        """
        if not self.outputs:
            self._layout(item_id)
        start_x, start_y, start_out, start_ok = to_norm(self.outputs, int(start[0]), int(start[1]))
        end_x, end_y, end_out, end_ok = to_norm(self.outputs, int(end[0]), int(end[1]))
        record = {"from": [int(start[0]), int(start[1])], "to": [int(end[0]), int(end[1])],
                  "output": start_out.name if start_out else None,
                  "same_output": bool(start_out and end_out
                                      and start_out.name == end_out.name),
                  "reachable": bool(start_ok and end_ok)}
        if not (record["reachable"] and record["same_output"]):
            record["commands"] = None
            record["note"] = ("the two points are not both on one reachable output; a drag across "
                              "outputs cannot be expressed as one normalised pair")
            if self.artifacts is not None:
                self.artifacts.save_detection(item_id, "action", record, step="drag-refused")
            return record
        width, height = start_out.logical
        record["norm"] = [[round(start_x, 6), round(start_y, 6)],
                          [round(end_x, 6), round(end_y, 6)]]
        record["output"] = start_out.name
        drag_and_drop((start_x, start_y), [(end_x, end_y)], width=width, height=height)
        time.sleep(settle)
        record["commands"] = [f"mouseto {start_x:.6f} {start_y:.6f}", "buttondown left",
                              f"mouseto {end_x:.6f} {end_y:.6f}", "buttonup left"]
        if self.artifacts is not None:
            self.artifacts.save_detection(item_id, "action", record, step="drag")
        return record


def find_phrase_candidates(words, label: str, region: Sequence[int]) -> list[dict]:
    """Near-miss phrase matches, for the evidence trail when a control is not found.

    Recording what OCR *almost* read is what makes a failed locator reviewable: a missing word list
    turns "the control is not on this page" and "the label is spelled differently than assumed" into
    the same report.
    """
    from harness.gui.ocr import find_phrase as real_find

    candidates: list[dict] = []
    tokens = [token for token in label.lower().replace("&", " ").split() if token]
    for count in range(1, len(tokens)):
        partial = " ".join(tokens[:count])
        for hit in real_find(words, partial, region=region):
            candidates.append({"line": [item.word for item in hit["line"]][:8],
                               "matched": hit["matched"], "missing": hit["missing"],
                               "box": list(hit["first"].box)})
    return candidates[:4]
