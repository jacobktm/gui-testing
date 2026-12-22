"""Evidence payloads must serialize, or the error has to name the field.

Runs offline, on any machine: a temporary artifacts run directory only, no desktop.

Why this exists, measured 2026-12-22: the first COSMIC Settings batch died eight tests deep with
`TypeError: Object of type Word is not JSON serializable` and no indication of *which* field held the
OCR word.  The payload was `{"ocr_line": [Word, Word, Word]}` - the phrase locator returns word
records, and the workflow saved the records instead of their text.  Four call sites had the same
mistake, and the exception pointed at none of them.
"""
from __future__ import annotations

import pytest

from harness.artifacts import RunArtifacts
from harness.artifacts.store import ArtifactError, _unserializable_path
from harness.gui.ocr import Word


def test_a_clean_payload_is_saved_as_json(tmp_path):
    run = RunArtifacts.create(tmp_path)
    saved = run.save_detection("payload.clean", "verify", {"text": "Scroll with two fingers",
                                                          "box": [1, 2, 3, 4], "pixels": 416},
                               step="check")
    assert saved.path.is_file()
    assert "two fingers" in saved.path.read_text(encoding="utf-8")


def test_the_path_of_the_unserializable_field_is_named(tmp_path):
    """The exact shape of the bug: a Word sitting in a list of strings."""
    run = RunArtifacts.create(tmp_path)
    payload = {"control": "24-hour time",
               "ocr_line": ["24-hour", "time", Word("time", (1, 2, 3, 4))]}
    with pytest.raises(ArtifactError) as raised:
        run.save_detection("payload.words", "verify", payload, step="after")
    message = str(raised.value)
    assert "$.ocr_line[2]" in message, message
    assert "as_dict" in message, message
    assert "payload.words/verify" in message, message


def test_a_nested_dict_path_is_named_too(tmp_path):
    run = RunArtifacts.create(tmp_path)
    payload = {"data": {"marks": {"discs": [{"box": [0, 0, 16, 16],
                                             "mark": Word("x", (0, 0, 1, 1))}]}}}
    assert _unserializable_path(payload) == "$.data.marks.discs[0].mark"
    with pytest.raises(ArtifactError) as raised:
        run.save_detection("payload.nested", "verify", payload, step="marks")
    assert "$.data.marks.discs[0].mark" in str(raised.value)


def test_numpy_numbers_are_reported_by_path_as_well(tmp_path):
    """cv2 hands back numpy scalars, and `json` refuses them even though they look like ints."""
    import numpy as np

    run = RunArtifacts.create(tmp_path)
    with pytest.raises(ArtifactError) as raised:
        run.save_state("payload.numpy", "state", {"area": np.int64(184)}, step="state")
    assert "$.area" in str(raised.value)
    assert _unserializable_path({"area": np.int64(184)}) == "$.area"


def test_a_serializable_record_is_not_rejected(tmp_path):
    word = Word(word="Scroll", box=(94, 357, 34, 10), conf=94.0)
    assert _unserializable_path({"word": word.word, "box": list(word.box),
                                 "conf": float(word.conf)}) is None
    run = RunArtifacts.create(tmp_path)
    saved = run.save_detection("payload.record", "verify", word.as_dict(), step="word")
    assert saved.path.is_file()
    assert saved.relative_path.endswith("word.json") or "word" in saved.relative_path
