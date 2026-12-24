"""Checklist item 17: displays can be rearranged by dragging.

    - [ ] Plug in a second display. Displays can be rearranged via dragging.

The second sentence is the claim, and it has a witness that does not depend on pixels at all:
`cosmic-randr list` states each output's `Position:` and `cosmic-randr position` sets it, so the test
reads the arrangement, drags, and reads it again.  Measured on 10.17.90.120 (24.04, freshly
installed that day) on 2026-12-24, probe run `20261224T204714Z-7799a9`: the multimodal model picked
the tile at `[1184, 357]` in one call, the drag released at `[925, 357]`, and the compositor went
`HDMI-A-1 (0,0) / eDP-1 (1920,0)` -> `HDMI-A-1 (1920,0) / eDP-1 (0,0)`.  That is also the **first
witnessed drag** this harness has produced, which is why items 15, 19, 20 and 31 stopped being
blocked on "the drag verb is unproven".

What is *not* asserted here, and why the row in `docs/checklist-coverage.md` says "dragged half":

* the **first sentence** - that a second display is plugged in - is a precondition, not a claim about
  Settings.  It is established by reading two enabled outputs from the compositor; if the box has one,
  the test skips and says so.
* whether the **rearrangement is what the user meant** (which way is "correct") is not a property a
  checklist states, so the test asserts only that the drag changed the arrangement and that the
  arrangement is then put back.

Locating the tile is its own problem, measured rather than assumed: the page draws its instruction
(`Drag to rearrange them`) and a label row (`23.1" HDMI-A-1 external display`, `18.0" laptop
display`), but the pictures themselves are not text - OCR reads them as `je)` at conf 46 and `©` at
conf 66, and `eDP-1` appears nowhere as text - so the label clusters bound the **area** and the model
picks the tile inside it.  Ink segmentation was tried first and measures the arrangement *panel*, not
the tiles.  An aim the compositor did not accept is reported as a locator gap; only a drag that was
delivered to one reachable output and changed nothing is a finding about the control.
"""
from __future__ import annotations

import pytest

from harness.cosmic.displays import drag_target, positions, set_positions, tile_slots
from harness.cosmic.rows import content_box
from harness.gui.locate import locate
from harness.gui.ocr import OcrUnavailable, words_in_region

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ITEM = "displays.rearrange_by_dragging"
TILE_PROMPT = ("one of the two display **pictures** in the drag-to-rearrange area - the drawn monitor "
               "and the drawn laptop. Dragging a picture reorders the displays, so the aim has to be "
               "on the picture itself, not on the label or the settings row beneath it.")
TILE_CONTEXT = ("The area between the sentence 'Drag to rearrange them' and the display labels holds "
                "exactly two draggable pictures. A mark on the sidebar, on a label, or on a settings "
                "row is not one.")


@pytest.fixture
def displays_page(settings):
    nav = settings.go_to_page("displays", item_id=ITEM)
    if not nav.success:
        pytest.skip(f"Displays page unreachable: {nav.summary}")
    return nav


@pytest.fixture
def arrangement(settings):
    """The page, the area to look in, and the arrangement as the compositor states it.

    Everything a later assertion needs is measured here once, so a failure below is about the drag and
    not about whether the page could be read.
    """
    before = positions()
    if len(before) < 2:
        pytest.skip(f"item 17 needs a second display plugged in; this box reports {before}")
    frame, shot = settings._shoot(ITEM, "verify", "displays-page")
    if frame is None:
        pytest.skip("no frame to read the Displays page from")
    region = content_box(settings.window) if settings.window else None
    try:
        words = words_in_region(frame, region)
    except OcrUnavailable as error:
        pytest.skip(f"OCR unavailable, so the arrangement area cannot be bounded: {error}")
    band, slots = tile_slots(words)
    if not band or len(slots) < 2:
        pytest.skip(
            f"the arrangement area could not be bounded: band={band}, label columns={len(slots)}; "
            f"words read: {[word.word for word in words][:24]}")
    return {"before": before, "frame": frame, "path": getattr(shot, "path", shot),
            "band": band, "slots": slots}


def _drag_a_tile(settings, arrangement: dict, step: str) -> tuple[dict, dict]:
    """Find a tile and prove the aim by what a full drag does to the compositor's arrangement.

    `verify` is the stop condition because a tile is defined by what dragging it does: it reads the
    arrangement, drags from the candidate to the far side of the other display's column, re-reads, and
    puts the arrangement back so the next candidate starts where this one began.
    """
    outcome: dict = {}

    def attempt(x: int, y: int):
        start = positions()
        target = drag_target((x, y), arrangement["slots"])
        if target is None:
            return False, {"note": "no second display column to drag past"}
        record = settings.drag((x, y), target, item_id=ITEM)
        after = positions()
        moved = after != start
        if moved:
            settings._shoot(ITEM, "verify", "arrangement-after-drag")
            outcome["restore"] = set_positions(start)
        outcome.update({"drag": record, "before": start, "after": after, "target": list(target),
                        "moved_by": sorted(key for key in after
                                           if after.get(key) != start.get(key))})
        return moved, outcome

    found = locate(arrangement["frame"], arrangement["path"], TILE_PROMPT,
                   region=arrangement["band"], verify=attempt, artifacts=settings.artifacts,
                   item_id=ITEM, step=step, extra_context=TILE_CONTEXT)
    return found, outcome


def test_dragging_a_display_tile_rearranges_the_displays(settings, displays_page, arrangement):
    """The claim: a drag on a tile changes the arrangement the compositor holds."""
    found, outcome = _drag_a_tile(settings, arrangement, "tile")
    rounds = found.get("rounds") or []
    delivered = [item for item in rounds
                 if (item.get("verify") or {}).get("drag", {}).get("reachable")]

    if not found.get("aim"):
        if not rounds or all(item.get("candidates") == [] for item in rounds):
            pytest.skip(
                f"no candidate shapes to ask about in the arrangement area "
                f"(model calls {found.get('model_calls')}, region {arrangement['band']}) - a "
                f"tooling gap, not a statement about the control")
        if not delivered:
            pytest.skip(
                f"every aim was rejected before input: no delivered drag (rounds "
                f"{[{key: item.get(key) for key in ('aim', 'source')} for item in rounds]}) - a "
                f"tooling gap, not a statement about the control")
        pytest.fail(
            f"{len(delivered)} drag(s) were delivered to one reachable output and none changed the "
            f"arrangement: "
            f"{[{key: (item.get('verify') or {}).get(key) for key in ('before', 'after')} for item in rounds]}. "
            f"Region {arrangement['band']}, label columns {arrangement['slots']}.")

    assert outcome.get("after") != outcome.get("before"), (
        f"an aim was accepted without two position reads differing: {outcome}")
    moved_by = outcome.get("moved_by")
    assert moved_by, f"the arrangement changed but no output's position differs: {outcome}"
    print(f"[displays] drag from {found['aim']} (located by {found.get('source')}, released at "
          f"{outcome.get('target')}) moved {moved_by}: {outcome.get('before')} -> "
          f"{outcome.get('after')}", flush=True)

    restore = outcome.get("restore") or {}
    if not restore.get("restored"):
        # A box left rearranged misleads every later GUI test's geometry, but that is the test's
        # cleanup failing, not the checkbox failing, so it is reported and not asserted.
        print(f"[displays] WARNING: arrangement not restored - wanted {restore.get('wanted')}, "
              f"got {restore.get('got')}; run `cosmic-randr position` by hand before the next run",
              flush=True)


def test_dragging_a_tile_without_leaving_its_column_changes_nothing(settings, displays_page,
                                                                    arrangement):
    """The control that makes the assertion above mean something.

    A drag of a few pixels inside the same display's column must leave the arrangement alone.  Without
    this, a green "the drag rearranged" could be the arrangement moving on its own, or the two position
    reads straddling some unrelated reconfiguration.
    """
    found, _ = _drag_a_tile(settings, arrangement, "tile-for-noop")
    if not found.get("aim"):
        pytest.skip(f"no tile aim was proven, so the no-op case cannot be run: "
                    f"source={found.get('source')}, rounds={len(found.get('rounds') or [])}")
    x, y = found["aim"]
    slots = arrangement["slots"]
    here = min(slots, key=lambda slot: abs(slot["x"] - x))
    within_column = (here["left"] + here["right"]) // 2
    start = positions()
    nudged = (int(x + (within_column - x) * 0.2), int(y))
    settings.drag((x, y), nudged, item_id=f"{ITEM}.noop")
    after = positions()
    assert after == start, (
        f"a drag that stayed inside {here['words']!r}'s column rearranged the displays: "
        f"{start} -> {after}. Aim {[x, y]}, released {list(nudged)}, column "
        f"{here['left']}..{here['right']}.")
