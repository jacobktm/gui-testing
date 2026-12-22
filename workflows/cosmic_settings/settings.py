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

import time
from pathlib import Path
from typing import Any, Sequence

from harness.cleanup import register_cleanup
from harness.cosmic.rows import content_box, control_aim, effect_summary, looks_like_hover
from harness.cosmic.state import (
    CONFIG_ROOT,
    PAGE_IDS,
    STATE_ROOT,
    active_page,
    diff_config,
    run_witnesses,
    settings_running,
    snapshot_config,
    witness_changes,
)
from harness.display.randr import Output, cosmic_randr, frame_size, layout_report, output_at, to_norm
from harness.dotool import click, drag_and_drop, key, mouseto, send_keys, type_text
from harness.gui.driver import scratch_dir
from harness.gui.framediff import changed
from harness.gui.ocr import OcrUnavailable, find_phrase, ocr_line, words_in_region
from harness.screenshots import capture
from harness.workflows.base import Workflow, WorkflowResult

__all__ = ["CosmicSettingsWorkflow", "SIDEBAR_LABELS"]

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

#: labels that might turn on tiling, tried in order by `enable_tiling`.  None of them was readable on
#: Desktop -> Window management on 24.04 (measured 2026-12-22: that page reads `Super key action /
#: Floating windows / Window controls / Show active window hint / Focus navigation follows cursor /
#: ...`), which is why the tiling precondition is reported as unestablishable rather than faked.
TILING_LABELS = ("Enable tiling", "Window tiling", "Auto tiling", "Tiling")


def _crop(frame, box: Sequence[int]):
    """A [x, y, w, h] region of a frame, as OpenCV boxes report them.

    Exists so the same box can be cropped from two captures and compared, which is how a text field's
    own row becomes a witness instead of a guess.
    """
    if frame is None:
        return None
    x, y, width, height = (int(value) for value in box)
    return frame[max(0, y):y + height, max(0, x):x + width]


class CosmicSettingsWorkflow(Workflow):
    """Drives one COSMIC Settings window and records what each step did."""

    def __init__(self, artifacts=None):
        super().__init__(artifacts)
        self.window: list[int] | None = None
        self.outputs: list[Output] = []
        self.baseline = None
        self.frame: tuple[int, int] | None = None
        self._closed = False

    # ------------------------------------------------------------------ plumbing

    def _scratch(self) -> Path:
        """Intermediates only.  Evidence is moved into the run bundle by `_shoot`."""
        root = Path(scratch_dir()) / "cosmic-settings-scratch"
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _shoot(self, item_id: str | None, phase: str, step: str):
        """One frame: captured to scratch, moved into the bundle, returned as an array.

        Scratch is where intermediates live, and the bundle is where they must end up - a resumed run
        after a reboot finds scratch wiped, so any frame that supports a verdict is moved, not copied.
        """
        destination = self._scratch() / f"{step}-{int(time.time() * 1000)}.png"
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
        if self.artifacts is not None and item_id:
            from harness.artifacts import preserve_capture

            preserve_capture(self.artifacts, item_id, phase, step, full=shot.path)
        return frame, shot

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

    def open_settings(self, *, item_id: str = "cosmic_settings.session") -> WorkflowResult:
        """Launch COSMIC Settings from the launcher and measure the window it produced.

        The window is the region the launch changed - COSMIC gives the harness no window tool, and a
        leftover window makes that region the union of two windows, which corrupted the first
        identity check.  So an existing window is closed first.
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

        key("leftmeta")
        time.sleep(SETTLE["launcher"])
        type_text("cosmic settings", delay=0.09)
        time.sleep(SETTLE["type"])
        typed, _ = self._shoot(item_id, "setup", "02-typed")
        key("enter")
        time.sleep(SETTLE["enter"])
        opened, _ = self._shoot(item_id, "setup", "03-opened")
        if opened is None:
            return WorkflowResult(False, item_id, "no frame after launching COSMIC Settings")

        total, boxes = changed(self.baseline, opened)
        self.window = boxes[0] if boxes else None
        self._layout(item_id)
        focused = None
        if self.window:
            center = (self.window[0] + self.window[2] // 2, self.window[1] + self.window[3] // 2)
            focused = output_at(self.outputs, *center)

        alive = settings_running()
        report = {
            "window": self.window, "changed_pixels": total, "largest_boxes": boxes[:3],
            "frame": list(self.frame) if self.frame else None,
            "layout_frame": list(frame_size(self.outputs)),
            "frame_matches_layout": list(self.frame or ()) == list(frame_size(self.outputs)),
            "focused_assumed": focused.name if focused else None,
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
        after, _ = self._shoot(item_id, "cleanup", "99-closed")
        residual = 0
        if after is not None and self.baseline is not None:
            residual, _ = changed(self.baseline, after)
        gone = not settings_running()
        return WorkflowResult(gone, item_id,
                              f"settings closed={gone}, {residual} px still different from baseline",
                              {"back_to_baseline": residual < 20000, "changed_pixels": residual,
                               "process_alive": not gone})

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
        return WorkflowResult(bool(report["witness_matches"]), item_id,
                              f"active_page={page_id!r} expected {expected!r}, {pixels} px changed",
                              report)

    # ------------------------------------------------------------------- acting

    def act(self, control: str, *, item_id: str, witnesses: Sequence[str] = (),
            revert: str | None = None, group: Sequence[str] = (),
            config_roots: Sequence[Path] = (CONFIG_ROOT,)) -> WorkflowResult:
        """Change one named control and record what the system says before and after.

        `success` means a witness moved or a config key was written.  A frame that looks different is
        never sufficient: the click can land on a heading (116 px hover, no state) and still change
        pixels.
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
        report = {"control": control, "located": True, "ocr_line": line[0]["line_words"],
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

    def open_subpage(self, label: str, *, item_id: str) -> WorkflowResult:
        """Open a row inside the page content (Desktop > Panel, Sound > a device, Time > a section).

        There is no `active_page` id for most sub-pages - the file stores the top-level page - so the
        witness is the content itself: the words on screen after the click must differ from the words
        before it.  A click that produces only a hover highlight (under ~200 px) is reported as not
        having opened anything, which is how the heading-vs-row mistake surfaces.
        """
        if not self.window:
            opened = self.open_settings(item_id=item_id)
            if not opened.success:
                return opened
        frame, _ = self._shoot(item_id, "setup", f"subpage-before-{label.lower().replace(' ', '-')}")
        if frame is None:
            return WorkflowResult(False, item_id, "no frame to read the row from")
        box = content_box(self.window)
        try:
            before_words = words_in_region(frame, box)
        except OcrUnavailable as error:
            return WorkflowResult(False, item_id, str(error))
        line = find_phrase(before_words, label, region=box)
        if not line:
            report = {"label": label, "located": False,
                      "sample": " ".join(item.word for item in before_words[:60]),
                      "note": "the row was not readable; nothing was clicked"}
            if self.artifacts is not None:
                self.artifacts.save_detection(item_id, "detect", report, step="subpage")
            return WorkflowResult(False, item_id, f"row {label!r} not readable", report)
        aim = control_aim(line[0]["first"].box)
        clicked = self._click_frame(*aim, note=f"sub-page row {label!r}", item_id=item_id)
        after, _ = self._shoot(item_id, "verify", f"subpage-{label.lower().replace(' ', '-')}")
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
        report = {"label": label, "located": True, "ocr_line": line[0]["line_words"], "aim": list(aim),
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

    # ---------------------------------------------------------------- precondition
    def enable_tiling(self, *, item_id: str) -> WorkflowResult:
        """Turn on tiling if this release has a switch for it, and say what it found.

        Item 11's checkbox carries the precondition "Enable tiling".  Measured on 10.17.90.120
        (24.04, 2026-12-22), Desktop -> Window management reads `Super key action / Floating windows /
        Window controls / Show active window hint / Focus navigation follows cursor / ...` and contains
        **no tiling switch**, so the precondition cannot be established there by clicking.  Rather than
        invent a key name, this returns the words it read: the caller turns that into a skip whose
        reason is a measurement.
        """
        nav = self.go_to_page("desktop", item_id=item_id)
        if not nav.success:
            return WorkflowResult(False, item_id, f"Desktop page unreachable: {nav.summary}")
        sub = self.open_subpage("Window management", item_id=item_id)
        if not sub.success:
            return WorkflowResult(False, item_id, f"Window management did not open: {sub.summary}")
        content = self.content_words(item_id=item_id)
        text = content.get("text", "")
        for label in TILING_LABELS:
            if label.lower() not in text.lower():
                continue
            result = self.act(label, item_id=item_id, config_roots=(CONFIG_ROOT, STATE_ROOT))
            result.data = dict(result.data or {})
            result.data["precondition_page"] = "desktop/window-management"
            return result
        report = {"page": "desktop/window-management", "words": text[:600],
                  "tried": list(TILING_LABELS),
                  "note": "no tiling switch readable on this page in this release"}
        return WorkflowResult(False, item_id,
                              "no tiling switch on the Window management page in this release", report)

    def disable_tiling(self, *, item_id: str) -> WorkflowResult:
        """Best-effort inverse of `enable_tiling`; never asserts, because it runs in cleanup."""
        content = self.content_words(item_id=item_id)
        text = content.get("text", "")
        for label in TILING_LABELS:
            if label.lower() in text.lower():
                return self.act(label, item_id=f"{item_id}.disable-tiling",
                                config_roots=(CONFIG_ROOT, STATE_ROOT))
        return WorkflowResult(False, item_id, "nothing to disable: no tiling switch was readable")

    # -------------------------------------------------------------------- drag

    def panel_snapshot(self, *, item_id: str | None = None, height: int = 40,
                       output: str | None = None) -> tuple[object | None, list[int] | None]:
        """The panel strip of one output as a frame, plus its box - for pixel comparisons.

        Used by the panel and dock auto-hide items: "takes effect immediately" means the strip
        changed without the shell restarting, which is a pixel question about a known box.
        """
        frame, _ = self._shoot(item_id, "verify", "panel-strip")
        if frame is None:
            return None, None
        if not self.outputs:
            self._layout(item_id)
        target = None
        for candidate in self.outputs:
            if candidate.enabled and (output is None or candidate.name == output):
                target = candidate
                break
        if target is None:
            return None, None
        enabled = [out for out in self.outputs if out.enabled]
        origin_x = min(out.position[0] for out in enabled)
        origin_y = min(out.position[1] for out in enabled)
        box = [target.position[0] - origin_x, target.position[1] - origin_y,
               target.logical[0], height]
        return frame[max(0, box[1]):box[1] + height, max(0, box[0]):box[0] + box[2]], box

    def panel_band(self, *, item_id: str | None = None, height: int = 40,
                   output: str | None = None) -> dict[str, Any]:
        """Read the top panel strip of one output, as text.

        The panel is the out-of-band witness for the time-format and power-applet items: COSMIC draws
        a panel on every output, and the clock in it is what a person checks.  Measured on both COSMIC
        boxes, the band reads `Workspaces Applications Dec 21, 1:53PM` - 12-hour, the default - which
        is the before-state for the 24-hour and seconds items.
        """
        strip, box = self.panel_snapshot(item_id=item_id, height=height, output=output)
        if strip is None or box is None:
            return {"text": None, "note": "no frame or no layout: the panel cannot be read"}
        from harness.gui.ocr import ocr_line

        text = ocr_line(strip, [0, 0, box[2], box[3]])
        record = {"box": box, "text": text}
        if self.artifacts is not None and item_id:
            self.artifacts.save_detection(item_id, "verify", record, step="panel-band")
        return record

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

        This verb is **unproven on these boxes**: no checklist item that needs it (display tile
        rearrangement, panel auto-hide reveals, slider drags) has been witnessed yet, so it is here
        to be measured, not trusted.  The conversion rule is the same as for clicks - both endpoints
        must be on one output, and if they are not, no input is sent.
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
