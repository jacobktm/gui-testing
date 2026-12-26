"""Reading a seconds field out of OCR'd clock text: the pattern, and what it is allowed to conclude.

Harness self-tests, headless: they load the item's module by path and exercise pure functions, so no desktop is
touched and they run on any box.

They exist because of 24.04 bundle `20261226T063438Z-eaa5ff`, where item 33's preview half **failed** on this
evidence:

    com.system76.CosmicAppletTime/v1/show_seconds reads true, the page is showing a clock, and that clock has
    no seconds field: '> ti Date me time ... December 26, 2026 1:12:;04AM at Date & time ...'

The quoted string is the disproof of the sentence in front of it: `1:12:;04AM` is a clock **with** seconds -
`1:12`, a colon, a `;` misread for a digit, then `04`.  The strict pattern wanted `HH:MM:SS` and so this harness
reported a product fault for its own reading, on a run whose window placement, witnesses and toggles were all
correct.  The same class of mistake is what the panel-band work closed for the top panel; this is the page-text
half of it.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

_MODULE_PATH = (Path(__file__).resolve().parent.parent / "tests" / "cosmic-settings"
                / "test_time_format.py")


def _item_module():
    """The product item's module, loaded by path: the directory name contains a dash."""
    spec = importlib.util.spec_from_file_location("cosmic_test_time_format", _MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestTheSecondsFieldAsOcrActuallyReadsIt:
    """Every string here was read off a lab box; none is invented to fit the pattern."""

    def test_the_read_that_failed_the_item_is_recognised_as_showing_seconds(self):
        """24.04, bundle `20261226T063438Z-eaa5ff`: the exact page text that produced the wrong failure."""
        reading = _item_module()._seconds_in("December 26, 2026 1:12:;04AM at Date & time")
        assert reading["seen"] is True, (
            f"`1:12:;04AM` has a seconds field; the harness read it as absent and failed the product: {reading}")
        assert reading["how"] == "through punctuation noise", (
            "and the pass says so: a noisy read must be distinguishable from an exact one in the record")
        assert reading["token"] == "1:12:;04"

    def test_the_exact_form_still_reads_as_exact(self):
        """24.04, 2026-12-24: `3:18:36PM`, the string that taught the trailing `(?![\\d:])` lesson."""
        reading = _item_module()._seconds_in("December 24, 2026 at 3:18:36PM")
        assert reading["seen"] is True and reading["how"] == "exact" and reading["token"] == "3:18:36"

    def test_a_clock_without_seconds_reads_as_absent_and_that_is_a_claim_about_the_product(self):
        for text in ("December 24, 2026 at 2:02PM",          # the preview, 12-hour
                     "Dec 25, 22:30",                        # the panel, 24-hour, after the toggle
                     "Workspaces Applications Dec 25, 10:30PM",
                     "the time is 1:12 AM now"):
            reading = _item_module()._seconds_in(text)
            assert reading["seen"] is False, f"{text!r} shows no seconds and must not read as if it did: {reading}"
            assert reading["how"] == "clean clock, no seconds", (
                "this is the only case in which the item may fail the product, so the reading has to name the "
                "clean clock it is relying on")

    def test_garbage_claims_nothing_in_either_direction(self):
        """26.04's panel strip, bundle `20261226T015320Z-3112d8`: what tesseract returned for a legible clock."""
        for text in ("I ea ae eee", "ony es it", "ON.", "", "Date & time will update automatically"):
            reading = _item_module()._seconds_in(text)
            assert reading["seen"] is None, (
                f"{text!r} contains no well-formed clock, so neither 'seconds' nor 'no seconds' may be claimed")

    def test_the_tolerance_does_not_cross_whitespace(self):
        """The one way this pattern could invent a seconds field: reaching past the time to a later number."""
        for text in ("1:12, 2026", "22:30 - 45 minutes", "1:12 AM (2 of 3)", "10:30: the time"):
            reading = _item_module()._seconds_in(text)
            assert reading["seen"] is not True, (
                f"{text!r} has no seconds field: the noise between the minutes and any later digits includes "
                f"whitespace or a word character, and the pattern may not cross that ({reading})")

    def test_a_single_digit_seconds_field_is_still_seconds(self):
        """OCR drops digits too. `10:30:5` is a clock showing seconds, not a clock without them."""
        reading = _item_module()._seconds_in("Dec 26, 10:30:5 PM")
        assert reading["seen"] is True, reading


class TestTheItemUsesOneReadingRule:
    """Both halves of item 33 must decide "seconds?" the same way, or one half fails on the other's terms."""

    def test_only_the_helper_applies_the_seconds_patterns(self):
        """A stray `.search` in the item's own code re-opens the bug this file exists for."""
        import inspect

        module = _item_module()
        helper = inspect.getsource(module._seconds_in)
        whole = _MODULE_PATH.read_text()
        for name in ("CLOCK_SECONDS", "CLOCK_SECONDS_NOISY"):
            outside = whole.count(f"{name}.search(") - helper.count(f"{name}.search(")
            assert outside == 0, (
                f"{name}.search( is used outside `_seconds_in` {outside} time(s): the preview half and the panel "
                "half would then disagree about what a seconds field is")

    def test_the_preview_half_re_reads_before_it_concludes(self):
        """A page-text read is as bimodal as a panel crop, so one read is not evidence."""
        text = _MODULE_PATH.read_text()
        assert "preview-reread" in text, (
            "the preview half must re-read the page when its first read held no well-formed clock")
        assert "could not be read well enough to say whether its clock has" in text, (
            "and when the second read is still unreadable it must skip, not fail")
