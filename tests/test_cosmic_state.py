"""Config diffing, witnesses, and the row geometry rules - offline, against measured numbers.

Runs offline, on any machine: no desktop, no input.  The geometry rules and the config-diff shape are
what the COSMIC Settings items assert through, and each number below was measured on the 24.04 box
(10.17.90.120, 2026-12-21) and is restated here so a change in the code has to contradict a
measurement to pass.

    /home/system76/testing/.venv/bin/python3 -m pytest tests/test_cosmic_state.py -q
"""
from __future__ import annotations

import json

import pytest

from harness.cosmic.rows import (
    content_box,
    control_aim,
    effect_summary,
    looks_like_hover,
    row_band,
)
from harness.cosmic.state import (
    active_page,
    diff_config,
    run_witness,
    run_witnesses,
    snapshot_config,
    witness_changes,
)
from harness.gui.framediff import changed, contains, overlaps, union_box
from harness.gui.ocr import Word

FIXTURES = "tests/fixtures"


# ---------------------------------------------------------------- witnesses

def test_a_witness_records_the_command_and_its_answer():
    record = run_witness("echo power")
    assert record["returncode"] == 0
    assert record["stdout"] == "power"
    assert record["answer"] == "power"
    assert record["command"] == "echo power", "a reviewer has to be able to re-run it"


def test_a_failing_witness_is_reported_not_raised():
    record = run_witness("test -n '' && echo yes")
    assert record["returncode"] != 0
    assert record["answer"] == "", "an empty witness is evidence, not an exception"


def test_a_witness_pipeline_works():
    record = run_witness("printf 'a\\nb\\n' | grep -c .")
    assert record["stdout"] == "2"


def test_witnesses_are_keyed_by_command_and_changes_are_named():
    before = {"profile": run_witness("echo balanced"), "zone": run_witness("echo Europe/London")}
    after = {"profile": run_witness("echo performance"), "zone": run_witness("echo Europe/London")}
    result = witness_changes(before, after)
    assert [item["command"] for item in result["moved"]] == ["profile"]
    assert result["moved"][0]["before"] == "balanced" and result["moved"][0]["after"] == "performance"
    assert [item["command"] for item in result["unchanged"]] == ["zone"]
    assert result["any"] is True

    both = run_witnesses(["echo a"])
    assert set(both) == {"echo a"} and both["echo a"]["answer"] == "a"


def test_a_config_snapshot_hashes_files_and_a_diff_names_the_key(tmp_path):
    root = tmp_path / "cosmic"
    (root / "com.system76.CosmicSettings/v1").mkdir(parents=True)
    key = root / "com.system76.CosmicSettings/v1/active_page"
    key.write_text('"power"', encoding="utf-8")
    (root / "empty").write_text("", encoding="utf-8")

    before = snapshot_config(root)
    assert sorted(before) == ["com.system76.CosmicSettings/v1/active_page", "empty"]
    size, digest = before["com.system76.CosmicSettings/v1/active_page"]
    assert size == len('"power"') and len(digest) == 12

    key.write_text('"sound"', encoding="utf-8")
    (root / "network_airplane_mode").write_text("true", encoding="utf-8")
    after = snapshot_config(root)

    diff = diff_config(before, after)
    assert diff["appeared"] == ["network_airplane_mode"], "defaults appear on first write"
    assert diff["changed"] == ["com.system76.CosmicSettings/v1/active_page"]
    assert diff["gone"] == []

    (root / "empty").unlink()
    assert diff_config(before, snapshot_config(root))["gone"] == ["empty"]


def test_a_missing_config_root_is_empty_not_an_error(tmp_path):
    assert snapshot_config(tmp_path / "nope") == {}


def test_active_page_reads_the_json_string_the_daemon_writes(monkeypatch, tmp_path):
    import harness.cosmic.state as state

    page = tmp_path / "active_page"
    page.write_text('"network-and-wireless"', encoding="utf-8")
    monkeypatch.setattr(state, "ACTIVE_PAGE", page)
    assert state.active_page() == "network-and-wireless"

    page.write_text("not json", encoding="utf-8")
    assert state.active_page() is None, "a corrupt state file reads as unknown, not as a page"
    monkeypatch.setattr(state, "ACTIVE_PAGE", tmp_path / "absent")
    assert state.active_page() is None


def test_the_measured_page_ids_are_not_the_sidebar_labels():
    """`Displays` is `display`; `Network & wireless` is `network-and-wireless`.

    Measured by clicking each page and reading the file (runs/nav3).  A test that asserted the label
    would fail on a working desktop.
    """
    from harness.cosmic.state import PAGE_IDS

    assert PAGE_IDS["displays"] == "display"
    assert PAGE_IDS["network"] == "network-and-wireless"
    assert PAGE_IDS["input"] == "input-devices"
    assert PAGE_IDS["power"] == "power"
    assert json.dumps(PAGE_IDS)  # ids are plain strings, ready for the evidence bundle


# ------------------------------------------------------------------- rows

def test_the_content_box_excludes_the_sidebar_and_header():
    box = content_box([100, 100, 1000, 800])
    assert box == [340, 170, 760, 730]
    assert box[0] + box[2] == 1100, "the box ends at the window's right edge, so no wallpaper is read"


def test_a_radio_ring_outside_its_label_is_inside_the_row_band():
    """runs/ctl3: the word `Balanced` at x~2790, the ring that changed at x 2720..2736."""
    word_box = [2790, 300, 80, 16]
    band = row_band(word_box)
    assert band == [2726, 292, 144, 32], "4 line-heights left (64 px), half a line above and below"
    assert contains(band, 2728, 308), "the ring is left of the word and inside the band"
    assert contains(band, 2736, 308)
    assert not contains(word_box, 2728, 308), "the word box alone would miss it"


def test_the_aim_is_the_row_middle_not_the_first_word():
    assert control_aim([2790, 300, 80, 16]) == (2830, 308)


def test_a_hover_sized_change_is_reported_as_aiming_at_the_wrong_thing():
    """116 px with no state change: the measured signature of clicking a section heading.

    Nothing classifies headings from geometry here - on the one measured pair, the heading
    `Keyboard shortcuts` and the row `View and customize shortcuts` differ only in text - so the
    effect and the witnesses decide, and the harness says "hover only" instead of "step passed".
    """
    assert looks_like_hover({"changed_pixels": 116, "changed_at_other_control": []}) is True
    assert looks_like_hover({"changed_pixels": 416, "changed_at_other_control": ["Balanced"]}) is False
    assert looks_like_hover({"changed_pixels": 0, "changed_at_other_control": []}) is False, \
        "no change at all is a missed click, not a hover"


def test_effect_summary_reports_the_repaint_at_the_sibling_not_the_aim():
    """The 416 px repaint at the previously selected ring, as an assertion.

    Two frames are synthesised here: a change only at the sibling's ring.  On the real run this came
    from clicking `High performance` and seeing the `Balanced` ring repaint.
    """
    import numpy as np

    before = np.full((400, 900, 3), 30, dtype="uint8")
    after = before.copy()
    after[300:316, 200:216] = 200  # the sibling's ring repaints
    summary = effect_summary(before, after, aim=(500, 308),
                             group_boxes=[("Balanced", [220, 300, 80, 16])])
    assert summary["changed_pixels"] > 0
    assert summary["changed_at_aim"] is False
    assert summary["changed_at_other_control"] == ["Balanced"]


# ------------------------------------------------------------- frame diff

def test_the_two_accents_differ_only_where_the_marks_are():
    """The default-accent and red-accent fixtures differ in ~5000 px, at the marks.

    This is the frame-diff equivalent of the accent rule: a diff of two frames of the *same* page
    state is not a click effect, so a check that compares frames must compare them around the action.
    """
    import cv2

    default = cv2.imread(f"{FIXTURES}/touchpad_radio_groups.png")
    red = cv2.imread(f"{FIXTURES}/touchpad_radio_groups_red_accent.png")
    assert default is not None and red is not None
    total, boxes = changed(default, red)
    assert total > 3000, f"only {total} px differ - the fixtures are not two accents"
    assert boxes, "the marks changed"
    assert contains(boxes[0], 68, 60), "the first radio disc is inside the largest changed box"
    assert changed(default, default)[0] == 0
    assert changed(default, default[:10])[0] == 0, "a mode change mid-test is not comparable"


def test_box_arithmetic_matches_opencv_boxes():
    assert overlaps([0, 0, 10, 10], [9, 9, 10, 10])
    assert not overlaps([0, 0, 10, 10], [11, 0, 10, 10])
    assert union_box([[0, 0, 10, 10], [20, 5, 10, 10]]) == [0, 0, 30, 15]
    assert union_box([]) is None


def test_words_carry_their_boxes_into_the_evidence():
    word = Word(word="power", box=[10, 20, 30, 14], conf=96.0)
    assert word.as_dict() == {"word": "power", "box": [10, 20, 30, 14], "conf": 96.0,
                              "reading": "normal"}
    assert word.center == (25, 27)
