"""OCR over a real COSMIC Settings crop, plus the geometry conventions of the layout layer.

Runs offline, on any machine: the fixture is a 740x440 crop of the Touchpad & mouse page taken on
10.17.90.120 (Pop!_OS 24.04, COSMIC) on 2026-12-21, and the assertions below are the words that
crop actually reads - 43 words, conf 86-97.  They are written from that measurement, not from what
the page is expected to say, which is the only way this test can catch the failure mode it exists
for: an OCR change or missing language pack that returns *fewer* words and makes a page look empty.

    /home/system76/testing/.venv/bin/python3 -m pytest tests/test_gui_ocr.py -q
"""
from __future__ import annotations

from pathlib import Path

import pytest

from harness.gui.ocr import (
    OcrUnavailable,
    find_phrase,
    find_word,
    ocr_line,
    overlaps,
    read_words,
    tesseract_available,
    words_in_region,
)

FIXTURE = Path(__file__).parent / "fixtures" / "touchpad_radio_groups.png"


@pytest.fixture(scope="module")
def canvas():
    import cv2

    image = cv2.imread(str(FIXTURE))
    assert image is not None, f"fixture missing: {FIXTURE}"
    return image


@pytest.fixture(scope="module")
def words(canvas):
    return read_words(canvas)


def test_tesseract_and_english_are_present():
    report = tesseract_available()
    assert report["ok"], report["problems"]
    assert "eng" in report["langs"]


def test_the_crop_reads_as_the_page_it_is(words):
    """43 words, and the specific words the page really shows.

    A page that yields a handful of words is how a missing `tesseract-ocr-eng` presents itself, so
    the count is asserted along with the content.  Words are checked as a set, not as phrases: the
    reading order is by y then x, and a row whose words sit at slightly different baselines comes
    back out of order (`... fingers Secondary three two`), which is why phrases are assembled by
    `find_phrase` rather than assumed from the list order.
    """
    assert len(words) >= 30, f"only {len(words)} words read - the OCR path is degraded"
    seen = {entry.word.lower() for entry in words}
    for word in ("click", "behavior", "secondary", "tap", "drag", "scrolling", "scroll",
                 "fingers"):
        assert word in seen, f"{word!r} missing from {sorted(seen)}"


def test_word_boxes_are_frame_coordinates_of_the_crop(words):
    heading = find_word(words, "Scrolling")
    assert heading, "the Scrolling section heading should be readable"
    assert heading[0].box == (42, 314, 59, 14)
    assert heading[0].center == (42 + 29, 314 + 7)


def test_a_multi_word_label_is_found_as_a_line_not_a_token(words):
    """The row is addressed by its first word, but only once the rest of the label is on that line.

    `Secondary click` legitimately matches **two** lines in this crop - two different radio rows
    begin with the same words - which is why the row band, not the text, decides the click.
    """
    assert [hit["first"].word for hit in find_phrase(words, "Scroll with two fingers")] == ["Scroll"]
    two_finger = find_phrase(words, "Scroll with two fingers")[0]
    assert two_finger["matched"] == 4 and not two_finger["missing"]

    rows = find_phrase(words, "Secondary click")
    assert len(rows) == 2, "two radio rows start with the same words; text alone cannot pick one"
    assert rows[0]["first"].box[1] != rows[1]["first"].box[1]

    assert find_phrase(words, "Scroll with three fingers") == [], "not present in this crop"


def test_region_filtering_keeps_a_sidebar_label_from_matching_page_copy(canvas):
    """Cropping before reading is what stops a word in one region addressing a word in another."""
    top = words_in_region(canvas, (0, 0, 740, 200))
    bottom = words_in_region(canvas, (0, 300, 740, 140))
    assert "Scrolling" not in [entry.word for entry in top]
    assert "Scrolling" in [entry.word for entry in bottom]
    assert "Behavior" in [entry.word for entry in top]
    assert "Behavior" not in [entry.word for entry in bottom]
    assert find_word(bottom, "Behavior") == []


def test_the_radio_markers_are_not_readable_which_is_why_the_witness_is_a_shape(words):
    """The filled discs come back as `©`, never as a state word.

    Measured on this crop: three markers read as `©`/`©)` at conf 86-93.  Nothing in the text says
    which row is selected, so a selection check has to look at the disc (harness.gui.marks) and the
    configured accent, and an item that only reads words cannot see a radio change at all.
    """
    marks = [entry for entry in words if entry.word in ("©", "©)") or "(c)" in entry.word.lower()]
    assert marks, "the radio markers should OCR as punctuation, not words"
    assert all(entry.conf < 95 for entry in marks)
    assert not [entry for entry in words if entry.word.lower() in ("selected", "enabled", "on")]


def test_one_band_reads_with_the_single_line_mode_and_one_does_not(canvas):
    """`ocr_line` is a narrow tool, and the fixture shows both sides of that.

    Measured: the `Click Behavior` heading reads exactly, and the 14px `Scrolling` heading reads
    `ee` - while the word pass reads `Scrolling` at conf 97.  The panel band on the 24.04 box
    (`Workspaces Applications Dec 21, 1:53PM`) reads cleanly this way.  So a single-line read is
    used only for bands whose text is already known to be one line, and never as the only witness
    that words exist on a page.
    """
    assert ocr_line(canvas, (0, 10, 300, 26)) == "Click Behavior"
    assert ocr_line(canvas, (30, 308, 300, 26)) != "Scrolling"
    assert [entry.word for entry in find_word(read_words(canvas), "Scrolling")], \
        "the word pass is what sees that heading"
    assert ocr_line(canvas, (0, 0, 0, 0)) == "", "an empty box is empty, not an error"


def test_overlap_dedup_ignores_two_pixel_differences():
    assert overlaps((0, 0, 10, 10), (8, 8, 10, 10))
    assert not overlaps((0, 0, 10, 10), (13, 0, 10, 10))


def test_a_broken_ocr_setup_raises_instead_of_reading_an_empty_page(monkeypatch, canvas):
    """A missing language pack must not look like a page with no words on it."""
    monkeypatch.setattr("harness.gui.ocr.tesseract_available",
                        lambda: {"binary": None, "langs": [], "ok": False,
                                 "problems": ["tesseract not on PATH"]})
    with pytest.raises(OcrUnavailable) as raised:
        read_words(canvas)
    assert "check_setup.py" in str(raised.value)
