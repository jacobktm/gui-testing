"""Reading what the panel draws, when the pixels are clear to a person and not to tesseract.

These are harness self-tests: they run over recorded readings and a stubbed model, and touch no desktop.  They
exist because of what happened on 26.04 (bundle `20261226T015320Z-3112d8`).  Two product items - the top-panel
half of the 24-hour item and the seconds item - were decided by this string:

    before-state was not a 12-hour panel clock: 'I ea ae eee'

That is what `tesseract` returns for a 2560x40 crop of a scale-100 % panel whose clock text measures 13 px.  The
crop itself, archived in that bundle and looked at afterwards, plainly draws `Dec 25, 7:58 PM`.  So the harness
failed a control it had never read, and did so with a message that blamed the panel.

Three separate defects, each pinned here:

* **the winner among readings was chosen by character count**, so noise beat signal;
* **nothing marked a reading legible or not**, so a caller could not tell "the clock is wrong" from "I cannot
  read the clock" - and skipped neither;
* **no second reader.**  The model that already picks marked candidates can transcribe the same crop, and the
  answer parser understood only `PICK:`, not a `TEXT:` answer.

Run on a lab box (`pytest tests/test_band_reading.py`), never on the dev workstation.  With
`RUN_DESTRUCTIVE_TESTS` defaulting off, collecting this file cannot arm reboot machinery - the rule that stopped
a bare `pytest tests/` replaying 185 tests on 10.17.90.120 on 2026-12-25.
"""
from __future__ import annotations

import importlib

from harness.gui.set_of_mark import answer_segment
from workflows.cosmic_settings.settings import CLOCK_TOKEN, pick_band_reading

#: The module, taken by `importlib` rather than by `from harness.gui import locate`: the package re-exports the
#: **function** `locate` under that same name, so the plain import binds the function and `monkeypatch.setattr`
#: then fails on it ("function `locate` has no attribute `ask_about_sheet`") - measured on 10.17.91.235 the
#: first time these tests ran.
locate_module = importlib.import_module("harness.gui.locate")

#: The reading that decided two product verdicts, copied out of that bundle's `012-top-band.json`.
NOISE = {"output": "HDMI-A-1", "box": [0, 0, 2560, 40], "height": 40, "edge": "top", "scale": 1.0,
         "text": "I ea ae eee", "characters": 11, "how": "ocr"}

#: The same crop, read by looking at it.  Shorter than the noise at 72 px, which is the point.
CLOCK = {"output": "HDMI-A-1", "box": [0, 0, 2560, 56], "height": 56, "edge": "top", "scale": 1.0,
         "text": "Workspaces  Applications  Dec 25, 7:58 PM", "characters": 43, "how": "ocr"}


class TestWhichReadingWins:
    def test_noise_alone_is_reported_as_unreadable_and_not_as_a_clock(self):
        best = pick_band_reading([dict(NOISE), dict(NOISE, height=56), dict(NOISE, height=72)])
        assert best is not None
        assert best["plausible_clock"] is False, (
            "a band whose every reading is noise has to say so: the caller skips on this field instead of "
            "failing the panel, and that distinction is the whole point of it")
        assert "clock-shaped" in best["note"]

    def test_a_legible_reading_beats_a_longer_noisy_one(self):
        """Character count cannot be the ranking: the noise string is longer than the clock that beat it."""
        noisy = dict(NOISE, text="I ea ae eee " * 8, height=72)
        best = pick_band_reading([noisy, CLOCK])
        assert best["text"] == CLOCK["text"]
        assert best["plausible_clock"] is True
        assert best["height"] == CLOCK["height"], (
            "the reading that wins also decides which crop the text geometry is measured from")

    def test_every_reading_is_kept_so_the_verdict_is_checkable(self):
        best = pick_band_reading([NOISE, CLOCK])
        assert len(best["readings"]) == 2, (
            "the losing readings stay in the record: a reviewer checking 'it really was illegible' needs the "
            "strings that were tried, not only the one that won")

    def test_no_crops_at_all_is_not_a_reading(self):
        assert pick_band_reading([]) is None

    def test_the_token_that_decides_plausibility_is_a_clock_not_digits(self):
        assert CLOCK_TOKEN.search("Dec 25, 7:58 PM")
        assert CLOCK_TOKEN.search("08:01")
        assert not CLOCK_TOKEN.search("I ea ae eee")
        assert not CLOCK_TOKEN.search("1920x1080"), (
            "a resolution or a percentage is not a clock: a panel that reads out its own scaling must not pass "
            "as a legible time")


class TestTranscriptionAnswer:
    def test_the_text_marker_is_read_and_the_reasoning_is_not(self):
        raw = "The panel shows a date and a time in the middle.\nTEXT: Dec 25, 7:58 PM"
        assert answer_segment(raw, marker="text:") == "Dec 25, 7:58 PM"

    def test_the_pick_marker_still_works(self):
        """The parser gained a `marker` argument; the old default must not have moved."""
        raw = "The red box is the switch.\nPICK: red square"
        assert answer_segment(raw) == "red square"

    def test_a_reply_with_no_marker_falls_back_to_its_last_line(self):
        assert answer_segment("reasoning on one line\nlast thought") == "last thought"
        assert answer_segment(None, marker="text:") == ""

    def test_a_transcription_reply_becomes_text(self, monkeypatch):
        sent = {}

        def fake_ask(sheet_path, prompt, **kwargs):
            sent["sheet"] = sheet_path
            sent["prompt"] = prompt
            return "The digits read 7:58 in the middle.\nTEXT: Dec 25, 7:58 PM", {}

        monkeypatch.setattr(locate_module, "ask_about_sheet", fake_ask)
        answer = locate_module.transcribe_with_model("/tmp/whatever.png", "the top panel strip")
        assert answer["text"] == "Dec 25, 7:58 PM"
        assert answer["note"] is None
        assert "TEXT:" in sent["prompt"], "the prompt has to name the marker the parser looks for"
        assert sent["sheet"] == "/tmp/whatever.png"

    def test_no_transcription_is_a_missing_reading_not_an_error(self, monkeypatch):
        def fake_ask(sheet_path, prompt, **kwargs):
            return "Nothing here is legible.\nTEXT: NONE", {}

        monkeypatch.setattr(locate_module, "ask_about_sheet", fake_ask)
        answer = locate_module.transcribe_with_model("/tmp/whatever.png", "the top panel strip")
        assert answer["text"] is None
        assert "nothing" in (answer["note"] or "").lower()

    def test_a_model_that_never_answers_does_not_raise(self, monkeypatch):
        """A perception failure comes back as no reading: an exception here would become a product verdict."""
        def fake_ask(sheet_path, prompt, **kwargs):
            return None, {}

        monkeypatch.setattr(locate_module, "ask_about_sheet", fake_ask)
        answer = locate_module.transcribe_with_model("/tmp/whatever.png", "the top panel strip")
        assert answer["text"] is None
