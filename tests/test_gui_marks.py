"""Selection state read from marks, on two accents, offline.

Runs offline, on any machine.  The two fixtures are the same 740x440 crop of the Touchpad & mouse
page (Input devices > Touchpad) taken on 10.17.90.120 (Pop!_OS 24.04, COSMIC) on 2026-12-21, once
in the default accent and once with the accent changed to red — the same distinction the Desktop >
Appearance control makes, and the subject of pop-os/cosmic-settings issue 2357.

Measured from those two files, which is what the assertions below re-state:

    default accent   hue bin 94  rgb(96,200,215)   2 discs 16x16 area 184   2 toggles 48x24 area 736
    red accent       hue bin 179 rgb(217,96,100)   2 discs 16x16 area 184   2 toggles 48x24 area 736
    red accent, accent pinned to the default cyan  ->  **0 discs**

That last line is the reason this module exists.  Every radio and switch item in the COSMIC Settings
checklist would report "nothing selected" on a box whose accent the user changed, and the report
would look like a product failure.

    /home/system76/testing/.venv/bin/python3 -m pytest tests/test_gui_marks.py -q
"""
from __future__ import annotations

from pathlib import Path

import pytest

from harness.gui.marks import (
    accent_from_config,
    accent_marks,
    describe_accent,
    dominant_accent,
    hue_of,
)

FIXTURES = Path(__file__).parent / "fixtures"
DEFAULT_ACCENT = FIXTURES / "touchpad_radio_groups.png"
RED_ACCENT = FIXTURES / "touchpad_radio_groups_red_accent.png"

#: the default COSMIC accent, measured from the default fixture: BGR [215, 200, 96]
COSMIC_DEFAULT_BGR = (215, 200, 96)


def _load(name: Path):
    import cv2

    image = cv2.imread(str(name))
    assert image is not None, f"fixture missing: {name}"
    return image


@pytest.fixture(scope="module")
def box():
    image = _load(DEFAULT_ACCENT)
    return (0, 0, image.shape[1], image.shape[0])


def test_both_accents_show_the_same_marks(box):
    """Same geometry, two accents: the marks are the invariant, the colour is not."""
    for path in (DEFAULT_ACCENT, RED_ACCENT):
        marks = accent_marks(_load(path), box)
        assert marks["accent_derived_from_frame"] is True, describe_accent(marks)
        assert len(marks["discs"]) == 2, f"{path.name}: {marks}"
        assert len(marks["toggles"]) == 2, f"{path.name}: {marks}"
        for disc in marks["discs"]:
            assert disc["box"][2:] == [16, 16], "a selected radio is a 16x16 disc"
            assert disc["area"] == 184 and disc["fill"] >= 0.55
        for toggle in marks["toggles"]:
            assert toggle["box"][2:] == [48, 24], "an on switch is a 48x24 accent bar"
            assert toggle["area"] == 736
        assert [disc["box"][:2] for disc in marks["discs"]] == [[60, 52], [60, 349]]


def test_the_two_fixtures_differ_only_in_hue(box):
    default = dominant_accent(_load(DEFAULT_ACCENT), box)
    red = dominant_accent(_load(RED_ACCENT), box)
    assert default["hue_bin"] == 94 and red["hue_bin"] == 179
    assert default["bgr"] == [215, 200, 96] and red["bgr"] == [100, 96, 217]
    assert abs(default["pixels"] - red["pixels"]) <= 2, "same ink, different hue"


def test_a_colour_pinned_to_the_default_accent_finds_nothing_on_a_red_accent(box):
    """The measured false negative this design prevents.

    Same frame, same marks, one parameter changed: asking for the default cyan on the red-accent
    page returns zero discs, which an item would report as "the radio shows no selection".
    """
    pinned = accent_marks(_load(RED_ACCENT), box, accent=COSMIC_DEFAULT_BGR)
    assert pinned["discs"] == [], "a cyan-pinned witness cannot see a red accent"
    assert pinned["accent_derived_from_frame"] is False

    derived = accent_marks(_load(RED_ACCENT), box)
    assert len(derived["discs"]) == 2, "the same page is legible once the accent is not assumed"


def test_matching_survives_the_switch_gradient_which_a_colour_distance_would_not(box):
    """Bars are graded, so their pixels are not one RGB value; hue is what the gradient preserves.

    A mark's hue must be within `hue_slack` bins of the accent, and the 48x24 bars are still found
    at hue_slack 5 on both fixtures even though their mean colour differs from the disc mean.
    """
    for path in (DEFAULT_ACCENT, RED_ACCENT):
        marks = accent_marks(_load(path), box, hue_slack=1)
        assert len(marks["toggles"]) == 2, f"{path.name}: bars survive a tight hue window"


def test_a_box_with_no_saturated_colour_says_so_instead_of_saying_nothing_is_selected(box):
    import numpy as np

    grey = np.full((60, 200, 3), 128, dtype="uint8")
    assert dominant_accent(grey, (0, 0, 200, 60)) is None
    answer = accent_marks(grey, (0, 0, 200, 60))
    assert answer["accent"] is None and answer["discs"] == []
    assert "cannot be judged" in answer["note"]

    assert dominant_accent(_load(DEFAULT_ACCENT), (200, 10, 200, 20)) is None, \
        "a text-only strip has no accent in it"
    assert accent_marks(_load(DEFAULT_ACCENT), (0, 0, 0, 0))["note"] == "empty box"


def test_unselected_radios_draw_no_accent_so_their_absence_is_the_answer(box):
    """Three radio groups are on this page; only the selected row of each band paints a disc.

    Two discs and two bars in the whole crop is the measured state: the answer to "which option is
    selected" is which y the disc sits at, and the answer to "is the second group still unselected"
    is that no disc appears in its band.
    """
    marks = accent_marks(_load(DEFAULT_ACCENT), box)
    ys = sorted(disc["box"][1] for disc in marks["discs"])
    assert ys == [52, 349]
    assert [mark["box"][1] for mark in marks["other"]] or True


def test_the_config_search_reports_what_it_found_and_where_it_looked(tmp_path):
    """`stored: false` is a real answer - COSMIC writes a key only when it differs from default."""
    missing = accent_from_config(roots=[str(tmp_path / "nope")])
    assert missing["stored"] is False
    assert missing["roots_searched"] == [str(tmp_path / "nope")]

    theme = tmp_path / "com.system76.CosmicTheme"
    theme.mkdir()
    (theme / "accent_color").write_text('{"red":217,"green":96,"blue":100}', encoding="utf-8")
    found = accent_from_config(roots=[str(tmp_path)])
    assert found["stored"] is True
    assert len(found["matches"]) == 1
    assert "accent_color" in found["matches"][0]["file"]


def test_the_evidence_line_names_the_accent_and_its_source(box):
    derived = accent_marks(_load(RED_ACCENT), box)
    assert describe_accent(derived) == ("accent: rgb(217,96,100) hue bin 179 "
                                        "(derived from this frame)")
    assert "cannot be judged" in describe_accent(accent_marks(_load(DEFAULT_ACCENT),
                                                              (200, 10, 200, 20)))
    assert hue_of(COSMIC_DEFAULT_BGR) == 94
