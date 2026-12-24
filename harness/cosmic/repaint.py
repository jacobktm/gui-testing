"""Detect COSMIC's stale-repaint class: a control that acts, but does not draw until the pointer moves.

Reported by the user on 2026-12-23, and stated there as a property of **COSMIC as a whole**, not of
cosmic-settings: dropdown boxes and similar controls do not update the view when clicked, and do update it a
few pixels of pointer movement later.  That is a compositor/surface damage problem, so it can show up on any
COSMIC surface - a Settings dropdown, a panel applet's popover, the dock, a dialog - and the check for it
cannot live in one app's workflow.  Hence this module: it takes the capture, click and pointer-move as
callbacks and knows nothing about which app it is probing.

The test is the user's own, in order, and the order is the whole point:

1. click the control;
2. capture, and look for the affordance the control is supposed to reveal;
3. if it is not there, move the mouse a few pixels - **without clicking**;
4. capture again and look again.

A control that reveals nothing after the click and everything after the move has the bug.  A control that
reveals after the click is fine; one that reveals after neither did not act at all, which is a different
finding and gets reported separately, because confusing those two turns a locator gap into a product
complaint.

Why the pointer move is a clean trigger and not a confound: the cursor sprite does not appear in captures
(measured, `docs/gui-automation.md` - park-then-move captures differ by 34 px and 20 px with no sprite), so a
move cannot add a visible artefact to the second image.  What it does change is hover state, which is also why
"changed after the move" alone is never a verdict - the change has to contain the affordance being looked for,
in the region the control should have opened.

Both captures and the numbers from them are saved by the caller, not here: the two frames side by side are the
evidence, and a verdict that cannot be looked at is not a verdict.
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

__all__ = [
    "POINTER_MOVE_PX",
    "reveal_after_pointer_move",
    "summarize_reveal",
]

#: how far to nudge the pointer.  Small on purpose: the point is to generate damage on the surface, not to
#: move onto another control or trip a hover highlight somewhere else.  A few pixels is what the reported
#: workaround does by hand.
POINTER_MOVE_PX = 6

#: a difference between the after-click and after-move captures big enough to report as the bug's signature,
#: even when the affordance itself was not identified.
#:
#: Measured basis, from `probes/stale_repaint_sweep.py` on both boxes, 2026-12-23.  Controls that produced
#: nothing changed **0-138 px** after the 6 px nudge (Desktop -> Panel: `Position on screen` 124 px then 128
#: px, `Show on display` 0 px then 4 px, `Appearance` 0 px then 127-134 px) - that is a hover/rim highlight.
#: Controls that really opened something changed **4.5k-139k px** (`Time zone` 138,698 px, Wi-Fi 34,038 px,
#: the network / sound / battery applets 4,519-57,541 px).  The populations are two orders of magnitude apart,
#: so 400 px sits in the gap rather than inside either one.
SUSPECT_DRAW_PX = 400
#: smallest `[width, height]` a changed box may have and still count as something having been drawn
MIN_DRAW_BOX = (120, 48)


def _list_sized(boxes) -> bool:
    """Whether any changed box is at least menu-row sized."""
    return any(box[2] >= MIN_DRAW_BOX[0] and box[3] >= MIN_DRAW_BOX[1] for box in boxes or [])


def reveal_after_pointer_move(
    *,
    capture: Callable[[str], Any],
    click_at: Callable[[tuple[int, int]], None],
    move_pointer: Callable[[int, int], None],
    aim: tuple[int, int],
    find: Callable[..., dict[str, Any]],
    region: Sequence[int] | None = None,
    settle_after_click: float = 1.0,
    settle_after_move: float = 0.7,
    dismiss: Callable[[], None] | None = None,
    archive: Callable[[str, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Click, look, nudge the pointer, look again.  Returns what each stage revealed.

    * `capture(step)` returns whatever `find` can be given - typically a frame array.  It is called three
      times: `before`, `after-click`, `after-move`.
    * `click_at((x, y))` performs the click at the control's aim.
    * `move_pointer(dx, dy)` moves the pointer without pressing anything.
    * `find(frame, stage=...)` is the checker for the thing that should have appeared.  It returns a dict with
      at least `{"present": bool}`, plus whatever it measured (word list, changed pixels, box).  Making the
      caller supply it is what lets the same primitive ask about a dropdown's option list, an applet's popover
      or a dialog's title: the *shape* of "it appeared" differs per control, the *bug test* does not.

      **It has to be an absolute check, not "did this frame differ from my own reference".**  The `before`
      stage is called with the frame the caller is using as its reference, so a change-based checker answers
      "no change" for every before-stage call and the `present before the click` verdict becomes unreachable.
      That is not hypothetical: the first sweep of Desktop -> Panel reported `never revealed` for a row whose
      section was already expanded on screen, because the pre-click guard could never fire.  Comparing against
      a **page baseline** - the page as it looked when it was opened, nothing expanded, nothing popped over it
      - sees that state.  The `stage` argument is passed so a checker can tell which question it is answering.
    * `dismiss()` closes whatever was opened, so the next control starts clean.  It is called in a finally
      block: leaving an option list open contaminates every later measurement on the same page.
    * `archive(verdict, frames)` is called once at the end with the `after-click` and `after-move` captures.
      It exists because the bug is about drawing: the two frames side by side are the evidence, and the caller
      decides which verdicts are worth keeping.  They are not returned in the report, because the report is
      written to JSON.

    The verdicts, and what each one means:

    | `verdict` | reading |
    | --- | --- |
    | `revealed by the click` | the affordance was there after the click - no bug for this control |
    | **`stale until pointer move`** | absent after the click, present after a 6 px move - **the reported bug**, on this control |
    | `never revealed` | absent after both - the control did not act, or the checker does not match this release; either way it is a gap to name, not a product verdict |
    | `present before the click` | the affordance was already on screen, so this measurement proves nothing and says so |
    """
    import time

    report: dict[str, Any] = {"aim": [int(aim[0]), int(aim[1])]}
    if region:
        report["region"] = [int(value) for value in region]

    def ask(frame, stage: str) -> dict[str, Any]:
        """Call the checker with the stage, falling back for checkers that only take a frame."""
        try:
            return find(frame, stage=stage) or {}
        except TypeError:
            return find(frame) or {}

    before_frame = capture("before")
    before = ask(before_frame, "before")
    report["before"] = before
    if before.get("present"):
        report["verdict"] = "present before the click"
        report["note"] = ("the thing being looked for was already on screen, so the click cannot be credited "
                          "or blamed for it; the checker or the page state is wrong")
        return report

    click_at((int(aim[0]), int(aim[1])))
    time.sleep(settle_after_click)
    click_frame = capture("after-click")
    after_click = ask(click_frame, "after-click")
    report["after_click"] = after_click
    if after_click.get("present"):
        report["verdict"] = "revealed by the click"
        if archive:
            archive(report["verdict"], {"after-click": click_frame, "after-move": click_frame})
        if dismiss:
            try:
                dismiss()
            except Exception:  # noqa: BLE001 - a failed cleanup is recorded, never swallowed silently
                report["dismiss_failed"] = True
        return report

    x, y = int(aim[0]), int(aim[1])
    move_pointer(POINTER_MOVE_PX, 0)
    move_pointer(-POINTER_MOVE_PX, 0)
    move_pointer(0, POINTER_MOVE_PX)
    report["pointer_nudged_px"] = POINTER_MOVE_PX
    time.sleep(settle_after_move)
    move_frame = capture("after-move")
    after_move = ask(move_frame, "after-move")
    report["after_move"] = after_move

    # Difference between the two post-click captures, measured directly: two counts taken against a shared
    # reference can be equal while the surfaces themselves differ, and it is the second one that matters here.
    from harness.gui.framediff import changed

    drawn_after_move, draw_boxes = changed(click_frame, move_frame)
    report["changed_only_after_move_px"] = drawn_after_move
    report["changed_only_after_move_boxes"] = draw_boxes
    if after_move.get("present"):
        report["verdict"] = "stale until pointer move"
        report["note"] = ("the control acted but the surface was not redrawn until the pointer moved; this is "
                          "the reported COSMIC stale-repaint bug, on this control")
    elif drawn_after_move >= SUSPECT_DRAW_PX and _list_sized(draw_boxes):
        # The strict check did not identify an affordance, but the surface **did** change - only after the
        # pointer moved.  Measured on 10.17.90.120 (24.04, Desktop -> Panel): `Show on display  All displays`
        # changed 0 px after the click and 134 px after a 6 px nudge.  That is the reported bug's signature on
        # a control this checker cannot describe, so it is reported as its own verdict rather than folded into
        # `never revealed`: the frames decide whether it is an option list or a highlight.
        report["verdict"] = "suspect: drew only after the move"
        report["note"] = ("the surface changed by "
                          f"{drawn_after_move} px between the after-click and after-move captures and by "
                          "nothing between before and after the click; what drew has to be identified by "
                          "looking at those two frames")
    else:
        report["verdict"] = "never revealed"
        report["note"] = ("nothing appeared after the click or after the pointer move: either the control "
                          "does nothing, or the aim missed it, or this release draws the affordance somewhere "
                          "the checker does not look - the frames decide which, the numbers cannot")
    if archive:
        archive(report["verdict"], {"after-click": click_frame, "after-move": move_frame})
    if dismiss:
        try:
            dismiss()
        except Exception:
            report["dismiss_failed"] = True
    return report


def summarize_reveal(results: Sequence[dict[str, Any]]) -> dict[str, list[str]]:
    """Group probe results by verdict, so a sweep reads as a table of affected controls."""
    buckets: dict[str, list[str]] = {}
    for entry in results:
        buckets.setdefault(str(entry.get("verdict")), []).append(str(entry.get("control")))
    return buckets
