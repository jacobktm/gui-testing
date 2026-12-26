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
from pathlib import Path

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


class TestOnlyTheEdgeThatShouldHaveAClockAsksForAnotherLook:
    """The re-capture and the model fallback belong to the **panel**, not to every strip the harness crops.

    Measured in 26.04 bundle `20261226T064413Z-d3e102`: six lines of
    `[band] no clock in any bottom band read (['ony es it']); re-capturing once before asking the model` - for the
    **dock**, which draws icons and has never contained a clock.  Each line cost a fresh set of frames, and the
    model call that follows it would have been paid for as well, all of it asking a question with no answer.
    """

    @staticmethod
    def _workflow():
        from workflows.cosmic_settings.settings import CosmicSettingsWorkflow

        return CosmicSettingsWorkflow(artifacts=None)

    def test_an_unreadable_panel_asks_for_another_look(self):
        assert self._workflow()._band_needs_another_look([{"text": NOISE["text"]}], edge="top") is True, (
            "the top edge is for a clock, so a strip with no clock-shaped token was not read")

    def test_a_readable_panel_does_not(self):
        assert self._workflow()._band_needs_another_look([{"text": CLOCK["text"]}], edge="top") is False

    def test_a_dock_never_asks_for_a_clock(self):
        w = self._workflow()
        for text in ("", "ony es it", "ON.", "Files Web Mail"):
            assert w._band_needs_another_look([{"text": text}], edge="bottom") is False, (
                f"a dock reading of {text!r} is not evidence of a failed capture: the dock draws icons, and "
                "its items are verified in pixels, not words")

    def test_no_readings_is_not_something_to_retry(self):
        assert self._workflow()._band_needs_another_look([], edge="top") is False, (
            "capturing nothing is a different problem from a bad capture: retrying captures nothing again")

    def test_the_model_fallback_uses_the_same_edge_rule(self):
        """Both retries must agree, or one pays for a question the other has already refused."""
        source = Path(__file__).resolve().parent.parent.joinpath(
            "workflows/cosmic_settings/settings.py").read_text()
        assert source.count("_band_needs_another_look(") >= 3, (
            "the re-capture and the model fallback should share one criterion; found "
            f"{source.count('_band_needs_another_look(')} uses")


class TestBandReadingRetriesBeforeItGivesUp:
    """A band read goes capture -> re-capture -> model, in that order, and never further.

    The order is a cost decision made on measured numbers.  OCR of this surface is **bimodal**, not absent: on
    26.04 the same output at the same 40 px band gave

        'Workspaces Applications Dec 25, 10:30PM'   (52 characters, bundle 20261226T052609Z)
        'I ea ae eee'                               (11 characters, bundle 20261226T015320Z)

    with pixels that are plainly legible in both.  A second capture costs about two seconds and fixes most of
    that; a model call costs tens of seconds, so it is the second net rather than the first.
    """

    @staticmethod
    def _workflow():
        """A workflow with no screen: the crops come from a stub, and so does the model read."""
        from types import SimpleNamespace

        from harness.display.randr import Output
        from workflows.cosmic_settings import settings as settings_module

        workflow = settings_module.CosmicSettingsWorkflow(artifacts=None)
        workflow.outputs = [Output(name="HDMI-A-1", enabled=True, position=(0, 0), scale=1.0,
                                   mode=(2560, 1440, 60.0), xwayland_primary=True)]
        calls = {"captures": 0, "model": 0}

        def fake_strip(*, edge="top", item_id=None, height=40, output=None):
            calls["captures"] += 1
            # `.size` is checked by `panel_band` (an empty crop is not a crop), so the stub is an object with
            # that attribute rather than a list of rows.
            return SimpleNamespace(size=(2560, height), getpixel=lambda xy: 0), [0, 0, 2560, height]

        def fake_model(*, crops, edge, item_id):
            calls["model"] += 1
            if not fake_model.text:
                return None
            return {"output": "HDMI-A-1", "box": [0, 0, 2560, 72], "height": 72, "edge": edge,
                    "scale": None, "text": fake_model.text, "characters": len(fake_model.text),
                    "how": "model"}

        fake_model.text = None
        workflow.strip_snapshot = fake_strip
        workflow._band_with_model = fake_model
        return workflow, calls, settings_module

    def test_a_legible_first_capture_is_not_repeated(self, monkeypatch):
        workflow, calls, settings_module = self._workflow()
        monkeypatch.setattr(settings_module, "ocr_line",
                            lambda canvas, box, **kw: "Workspaces Applications Dec 25, 10:30PM")
        monkeypatch.setattr(settings_module, "read_words", lambda canvas, **kw: [])
        band = workflow.panel_band(item_id="x", model_fallback=True)
        assert band["plausible_clock"] is True
        assert calls["captures"] == len(settings_module.PANEL_BAND_HEIGHTS), (
            "one capture per band height: a strip that already reads as a clock must not cost a second frame set")
        assert calls["model"] == 0

    def test_a_noisy_capture_is_taken_again_before_the_model(self, monkeypatch):
        workflow, calls, settings_module = self._workflow()
        heights = len(settings_module.PANEL_BAND_HEIGHTS)
        seen = {"n": 0}

        def ocr(canvas, box, **kw):
            seen["n"] += 1
            # The second pass reads it: that is the bimodality measured on the box.
            return "I ea ae eee" if seen["n"] <= heights else "Dec 25, 10:30PM"

        monkeypatch.setattr(settings_module, "ocr_line", ocr)
        monkeypatch.setattr(settings_module, "read_words", lambda canvas, **kw: [])
        band = workflow.panel_band(item_id="x", model_fallback=True)
        assert band["plausible_clock"] is True, "the re-capture is what saved this reading"
        assert calls["model"] == 0, "the model is the second net, not the first"
        assert calls["captures"] == 2 * heights

    def test_two_noisy_captures_ask_the_model_once(self, monkeypatch):
        workflow, calls, settings_module = self._workflow()
        monkeypatch.setattr(settings_module, "ocr_line", lambda canvas, box, **kw: "I ea ae eee")
        monkeypatch.setattr(settings_module, "read_words", lambda canvas, **kw: [])
        workflow._band_with_model.text = "Dec 25, 7:58 PM"
        band = workflow.panel_band(item_id="x", model_fallback=True)
        assert calls["model"] == 1, "one question about the strip, not one per band height"
        assert band["how"] == "model" and band["plausible_clock"] is True
        assert band["text"] == "Dec 25, 7:58 PM"

    def test_nothing_legible_anywhere_reports_the_gap(self, monkeypatch):
        workflow, calls, settings_module = self._workflow()
        monkeypatch.setattr(settings_module, "ocr_line", lambda canvas, box, **kw: "I ea ae eee")
        monkeypatch.setattr(settings_module, "read_words", lambda canvas, **kw: [])
        band = workflow.panel_band(item_id="x", model_fallback=True)
        assert calls["model"] == 1, "the model is asked once the captures have failed, then not again"
        assert band["plausible_clock"] is False
        assert band["how"] == "ocr", (
            "the best of a set of noise readings is still what gets reported, with the note: a caller needs "
            "to see what was tried before something skipped")

    def test_the_model_is_not_asked_for_a_geometry_only_read(self, monkeypatch):
        """`model_fallback` defaults off: the slider and auto-hide items measure the strip, not its words."""
        workflow, calls, settings_module = self._workflow()
        monkeypatch.setattr(settings_module, "ocr_line", lambda canvas, box, **kw: "eee")
        monkeypatch.setattr(settings_module, "read_words", lambda canvas, **kw: [])
        band = workflow.panel_band(item_id="x")
        assert calls["model"] == 0, (
            "a failed text read costs those items nothing, and the two calls per item that would fix it are "
            "tens of seconds each")
        assert band["plausible_clock"] is False

    def test_a_strip_no_crop_can_produce_is_not_a_reading(self, monkeypatch):
        workflow, calls, settings_module = self._workflow()
        workflow.strip_snapshot = lambda **kw: (None, None)
        monkeypatch.setattr(settings_module, "ocr_line", lambda canvas, box, **kw: "Dec 25, 7:58 PM")
        band = workflow.panel_band(item_id="x", model_fallback=True)
        assert band.get("text") is None
        assert calls["model"] == 0, "there is nothing to ask a model about"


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
