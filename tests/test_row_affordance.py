"""Aiming at an icon OCR cannot name: the band it is searched in, and the ink that says where it is.

Harness self-tests.  They build synthetic frames and use recorded boxes, so they touch no desktop and can run on a
headless box.

They exist because of 26.04 bundle `20261226T064413Z-d3e102`, item `system.hostname_changes`: the two
`Device name` items skipped with a reason that blamed the row, while the annotated sheet saved by that same item
plainly draws the edit pencil.  The numbers say the aim never reached it:

    search band   [1723, 343, 82, 36]
    pencil ink    x 1701-1731, y 327-357        (read off that item's own annotated sheet)
    every aim     y = 361, x = 1749-1819        (nine of them)

So the band began 22 px right of the icon's left edge and 16 px below its top, and each aim was 4-34 px below the
ink.  Nothing about the product was involved: the harness was clicking beside the pencil, and typing then went to
the sidebar search field, which is what the page guard caught.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from workflows.cosmic_settings.settings import CosmicSettingsWorkflow

# The `Device name pop-os` row as that bundle recorded it: label word at y 356, 10 px tall; the value word's box
# ending at x 1715; the content area's right edge at 1805.
LABEL = SimpleNamespace(box=[1126, 356, 104, 10], word="Device")
VALUE = SimpleNamespace(box=[1670, 356, 45, 10], word="pop-os")
RIGHT_EDGE = 1805

# The pencil, read off the item's own annotated sheet.
PENCIL = {"left": 1701, "right": 1731, "top": 327, "bottom": 357}

#: The band that run actually searched, kept here so the regression is stated as a comparison and not a story.
OLD_BAND = [1723, 343, 82, 36]


def _workflow():
    return CosmicSettingsWorkflow(artifacts=None)


def _box_of(band):
    return {"left": band[0], "right": band[0] + band[2] - 1,
            "top": band[1], "bottom": band[1] + band[3] - 1}


def _overlaps(band, other):
    box = _box_of(band)
    return not (box["right"] < other["left"] or box["left"] > other["right"]
                or box["bottom"] < other["top"] or box["top"] > other["bottom"])


class TestTheBandTheIconIsSearchedIn:
    def test_the_old_band_missed_the_icon_on_both_axes(self):
        assert not _overlaps(OLD_BAND, PENCIL), (
            "the regression guard: if a future band builder reproduces this box, it has re-broken the item.  "
            f"band {_box_of(OLD_BAND)} does not overlap the pencil at {PENCIL}")

    def test_the_measured_row_produces_a_band_that_contains_the_pencil(self):
        left, top, width, height = _workflow()._affordance_band(LABEL, VALUE, RIGHT_EDGE)
        band = [left, top, width, height]
        box = _box_of(band)
        assert box["left"] <= PENCIL["left"] and box["right"] >= PENCIL["right"], (
            f"the band {box} must span the pencil's x range {PENCIL['left']}-{PENCIL['right']}")
        assert box["top"] <= PENCIL["top"] and box["bottom"] >= PENCIL["bottom"], (
            f"the band {box} must span the pencil's y range {PENCIL['top']}-{PENCIL['bottom']}: the icon's ink "
            "sits above the text line's mid-y, so a band centred on the text cannot contain it")

    def test_the_band_never_extends_past_the_row(self):
        left, top, width, height = _workflow()._affordance_band(LABEL, VALUE, RIGHT_EDGE)
        assert left + width == RIGHT_EDGE, "the row's right edge bounds the search on the right"
        assert left >= LABEL.box[0], (
            "the band must not run back over the label: that row's own words are not edit affordances")

    def test_the_band_does_not_start_from_the_value_words_right_edge_when_that_would_cut_the_icon(self):
        """The specific mistake: the value word's box reached *past* the icon on this arrangement."""
        assert VALUE.box[0] + VALUE.box[2] + 8 > PENCIL["left"], (
            "this is what the old code did: `value right + 8` = 1723, and the pencil starts at 1701")
        left, _, _, _ = _workflow()._affordance_band(LABEL, VALUE, RIGHT_EDGE)
        assert left < PENCIL["left"], "the reach back from the right edge is what saves it"

    def test_a_wide_row_still_starts_just_past_its_value(self):
        """The other case: when the value sits far from the row's right edge, `value + 8` is the tighter bound.

        Synthetic, not measured: its point is the rule, that the fixed reach is a floor on the band's width and
        never a reason to start further right than the value already does.
        """
        label = SimpleNamespace(box=[2200, 330, 104, 14])
        value = SimpleNamespace(box=[3080, 330, 65, 14])
        left, _, width, _ = _workflow()._affordance_band(label, value, 3700)
        assert left == 3080 + 65 + 8, (
            "the value's right edge is nearer than the reach back from 3700, so it wins")
        assert left + width == 3700
        assert width >= _workflow().AFFORDANCE_REACH_PX, (
            "and the band still spans at least the reach, so an icon anywhere in the row's right end is in it")


class TestTheInkThatSaysWhereTheIconIs:
    """`_ink_runs` reports the icon's own vertical centre, which is the figure the aims were missing."""

    @staticmethod
    def _frame():
        """A row drawn to the measured layout: icon ink high in the band, text line below it."""
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (400, 120), (28, 28, 30))
        draw = ImageDraw.Draw(image)
        draw.rectangle([60, 20, 90, 50], fill=(235, 235, 235))      # the "pencil": 30 x 30, top of the band
        for offset in range(0, 120, 16):                            # the text line, lower down
            draw.rectangle([100 + offset, 78, 108 + offset, 88], fill=(200, 200, 205))
        return image

    def test_a_run_reports_its_own_vertical_centre(self):
        runs = _workflow()._ink_runs(self._frame(), [0, 0, 400, 120])
        icon = [run for run in runs if run["left"] <= 60 <= run["right"]]
        assert icon, f"the icon ink was not found among {runs}"
        run = icon[0]
        assert 20 <= run["y"] <= 50, (
            f"the run's vertical centre is {run['y']}, outside the drawn ink at 20-50: an aim built from the "
            "text line's mid-y (78-88) is what made every aim on 26.04 land below the icon")
        assert run["top"] >= 18 and run["bottom"] <= 52, (
            f"the run reports ink from {run['top']} to {run['bottom']}; it should bracket what was drawn")

    def test_a_band_that_starts_below_the_icon_finds_no_icon(self):
        """Why the band builder matters more than the detector: the detector is fine, its window was not."""
        runs = _workflow()._ink_runs(self._frame(), [0, 60, 400, 60])
        assert not [run for run in runs if run["left"] <= 60 <= run["right"]], (
            "a band beginning at y 60 cannot see ink at 20-50 - which is exactly the 343-vs-327 of the real row")

    def test_the_background_is_measured_not_assumed(self):
        """The same ink on a light theme must be found by the same call."""
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (400, 120), (245, 245, 247))
        draw = ImageDraw.Draw(image)
        draw.rectangle([60, 20, 90, 50], fill=(30, 30, 34))
        for offset in range(0, 120, 16):
            draw.rectangle([100 + offset, 78, 108 + offset, 88], fill=(40, 40, 45))
        runs = _workflow()._ink_runs(image, [0, 0, 400, 120])
        assert runs, "a dark icon on a light page is the same problem inverted, and the background is measured"

    def test_an_empty_band_yields_no_runs(self):
        from PIL import Image

        image = Image.new("RGB", (100, 40), (28, 28, 30))
        assert _workflow()._ink_runs(image, [0, 0, 100, 40]) == []


class TestTheAimEvidenceKeepsBothNumbers:
    """What was proposed and what was clicked are different facts, and the bundle has to hold both."""

    def test_an_aim_records_the_proposal_and_the_ink_it_was_moved_onto(self):
        """The model's marks were close in x and low in y; the pixels get the last word.

        Over that 26.04 item's sheet the model answered `red (1703, 369)` and `green (1780, 365)` for a pencil at
        x 1701-1731, y 327-357: the x is right, the y is 12-38 px below the ink, because a mark drawn on a scaled
        sheet cannot be more precise than the mark.  So `try_point` snaps an aim onto the nearest ink run's centre
        and records both numbers.
        """
        text = (Path(__file__).resolve().parent.parent / "workflows" / "cosmic_settings"
                / "settings.py").read_text()
        assert "def snap_point" in text, "the snap is the fix for a mark that is right in x and wrong in y"
        assert '"proposed_as"' in text and '"snapped_to_ink"' in text, (
            "an aim that was moved has to say so, or the next reader re-diagnoses the same miss")
