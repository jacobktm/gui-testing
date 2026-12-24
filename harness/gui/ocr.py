"""Word-level reading of a frame: what the screen says, and where it says it.

The COSMIC Settings checklist is almost entirely text-addressed — "Sound", "Power & battery",
"Airplane Mode", a time zone name — and reading those words is cheaper and far more repeatable
than asking a vision model where they are.  Measured on the 24.04 box (side project runs/nav4,
2026-12-21): ten sidebar clicks aimed at OCR'd words changed the settings page on **10 of 10**
attempts, witnessed by `active_page`, with no model call at all.  The same runs recorded what OCR
is *not* good at, and this module is written around those measurements:

* one pass loses dark widgets.  The calculator's display reads `75` inverted and `E ;` not
  inverted, so a single pass loses every word inside a dark panel; two passes (normal + inverted)
  are merged, and boxes are deduplicated by overlap.
* `--psm 7` (single line) over a whole page returns noise.  The page-level reads that produced the
  label map used `--psm 11` with the TSV output, which gave 60-90 words per frame with boxes.
* OCR is not geometry.  A word's box is where its *ink* is, not where its row's click target is,
  so nothing here claims a control's position — callers combine a word with a row band
  (`workflows/cosmic_settings/rows.py`) and witness the effect separately.
* a missing language pack returns an empty page, which looks like a page with no words on it
  rather than a broken box, so `read_words` refuses with `OcrUnavailable` and points at
  `scripts/check_setup.py`.

Coordinates are frame pixels (the whole-layout screenshot), same convention as
`harness.display.randr`: origin-relative, converted per output only at the moment of clicking.
"""
from __future__ import annotations

import csv
import io
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

__all__ = [
    "Word",
    "OcrUnavailable",
    "tesseract_available",
    "read_words",
    "words_in_region",
    "find_word",
    "find_phrase",
    "ocr_line",
    "overlaps",
]

TESSERACT_TIMEOUT = 120.0


class OcrUnavailable(RuntimeError):
    """tesseract, or the English language pack, is missing from this machine.

    Raised rather than returning nothing: an empty word list is otherwise indistinguishable from a
    screen that legitimately has no text, which turns a setup gap into a failed product check.
    """


def tesseract_available() -> dict[str, Any]:
    """Whether the OCR path can run here, and what it is missing."""
    binary = shutil.which("tesseract")
    report: dict[str, Any] = {"binary": binary, "langs": [], "ok": False, "problems": []}
    if not binary:
        report["problems"].append("tesseract not on PATH")
        return report
    done = subprocess.run([binary, "--list-langs"], capture_output=True, text=True, timeout=30)
    langs = [line.strip() for line in (done.stdout or "").splitlines()
             if line.strip() and not line.startswith("List of")]
    report["langs"] = langs
    if "eng" not in langs:
        report["problems"].append("no 'eng' language pack (tesseract-ocr-eng)")
    if not report["problems"]:
        report["ok"] = True
    return report


@dataclass(frozen=True)
class Word:
    """One legible word, its box in frame pixels, and how confidently it was read."""

    word: str
    box: tuple[int, int, int, int]
    conf: float = 0.0
    reading: str = "normal"

    @property
    def center(self) -> tuple[int, int]:
        x, y, width, height = self.box
        return (x + width // 2, y + height // 2)

    def as_dict(self) -> dict[str, Any]:
        return {"word": self.word, "box": list(self.box), "conf": self.conf,
                "reading": self.reading}


def overlaps(a: Sequence[int], b: Sequence[int], *, tolerance: int = 2) -> bool:
    """Whether two boxes overlap.  Used to drop the duplicate an inverted pass re-reads."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw + tolerance <= bx or bx + bw + tolerance <= ax
                or ay + ah + tolerance <= by or by + bh + tolerance <= ay)


def _read_pass(image, tag: str, *, scale: int, min_conf: float,
               psm: int, scratch: Path | None = None) -> list[Word]:
    """One tesseract run over an upscaled copy of `image`, returning frame-scale boxes.

    The upscale is not cosmetic: at 1x the panel's 12-14 px text falls below what tesseract
    segments reliably, and the border gives the same margin the crop had before scaling.  Boxes are
    divided back down by `scale`, which is why they are floor-divided — a box may be one pixel
    short, never one pixel long, and callers widen row bands rather than trusting the exact edge.
    """
    import cv2

    big = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    big = cv2.copyMakeBorder(big, 16, 16, 16, 16, cv2.BORDER_CONSTANT, value=255)
    path = (scratch or Path("/tmp")) / f"ocr-{tag}.png"
    cv2.imwrite(str(path), big)
    try:
        done = subprocess.run(["tesseract", str(path), "stdout", "--psm", str(psm), "tsv"],
                              capture_output=True, text=True, timeout=TESSERACT_TIMEOUT)
    finally:
        path.unlink(missing_ok=True)
    if done.returncode != 0:
        raise OcrUnavailable(f"tesseract exited {done.returncode}: {(done.stderr or '').strip()[:200]}")
    found: list[Word] = []
    for row in csv.DictReader(io.StringIO(done.stdout or ""), delimiter="\t"):
        text = (row.get("text") or "").strip()
        if not text:
            continue
        try:
            conf = float(row.get("conf") or -1)
        except ValueError:
            conf = -1.0
        if conf < min_conf:
            continue
        try:
            box = (int(row["left"]) // scale, int(row["top"]) // scale,
                   int(row["width"]) // scale, int(row["height"]) // scale)
        except (KeyError, ValueError):
            continue
        found.append(Word(word=text, box=box, conf=conf, reading=tag))
    return found


def read_words(canvas, *, scale: int = 3, min_conf: float = 40.0, psm: int = 11,
               scratch: Path | None = None) -> list[Word]:
    """Every legible word in `canvas` (a BGR array), in frame coordinates.

    Two readings — normal and inverted — merged by overlap, because one reading loses whole
    widgets (see the module docstring).  Sorted top-to-bottom, left-to-right, so a caller reading
    a list back sees the page in the order a person would.
    """
    availability = tesseract_available()
    if not availability["ok"]:
        raise OcrUnavailable(
            "OCR is not usable on this machine: %s. Run scripts/check_setup.py --install."
            % "; ".join(availability["problems"]))
    import cv2

    gray = cv2.cvtColor(canvas, cv2.COLOR_BGR2GRAY)
    found = _read_pass(gray, "normal", scale=scale, min_conf=min_conf, psm=psm, scratch=scratch)
    for entry in _read_pass(cv2.bitwise_not(gray), "inverted", scale=scale, min_conf=min_conf,
                            psm=psm, scratch=scratch):
        if any(overlaps(entry.box, kept.box) for kept in found):
            continue
        found.append(entry)
    found.sort(key=lambda item: (item.box[1], item.box[0]))
    return found


def words_in_region(canvas, box: Sequence[int], **kwargs) -> list[Word]:
    """Words inside one frame box, returned in **frame** coordinates.

    Cropping before OCR is what makes a page read cleanly (fewer competing regions for the
    segmenter) and keeps a sidebar label from matching the same word in the content area.  The
    offset is added back so callers can click what they read.
    """
    x, y, width, height = (int(value) for value in box)
    crop = canvas[max(0, y):y + height, max(0, x):x + width]
    if crop.size == 0:
        return []
    return [Word(word=entry.word,
                 box=(entry.box[0] + x, entry.box[1] + y, entry.box[2], entry.box[3]),
                 conf=entry.conf, reading=entry.reading)
            for entry in read_words(crop, **kwargs)]


def find_word(words: Iterable[Word], text: str, *, region: Sequence[int] | None = None,
              exact: bool = True) -> list[Word]:
    """Words matching `text`, optionally restricted to a frame box.

    `region` filtering uses the word's own centre, so a word whose box sticks out of a scroll
    panel's edge still counts as inside it.
    """
    wanted = text.strip().lower()
    hits: list[Word] = []
    for entry in words:
        got = entry.word.strip().lower()
        matched = (got == wanted) if exact else (wanted in got)
        if not matched:
            continue
        if region:
            cx, cy = entry.center
            rx, ry, rw, rh = (int(v) for v in region)
            if not (rx <= cx < rx + rw and ry <= cy < ry + rh):
                continue
        hits.append(entry)
    return sorted(hits, key=lambda item: -item.conf)


def _tokens(label: str) -> list[str]:
    return [token for token in label.lower().replace("&", " ").split() if token]


def find_phrase(words: Iterable[Word], label: str, *, region: Sequence[int] | None = None,
                line_tolerance: int | None = None) -> list[dict]:
    """Candidate lines that read as a multi-word label, best-supported first.

    A single token is not enough to aim a click: the word `Power` appears both as the sidebar row
    and inside page content, and the page-content copy OCRs at *higher* confidence, so "highest
    confidence match" picks the wrong one.  A candidate line therefore has to carry the label's
    other words to the right of the first one, and the score is the number of following tokens
    found on the same line.

    A row may carry more words than the label being searched for, and that is fine: the rule is that
    every token appears somewhere to the right on the same line, not that the line stops there.
    Measured on the 24.04 Date & time page on 2026-12-24, the time applet's row draws
    `Date`(x 806) `&`(840) `time`(854) `applet`(887) `settings`(932) - `find_phrase(words,
    "Date & time applet")` matches it, and the row was never the problem the way it looked at 21:04
    that day, when the frames on that page read as `.`, `/` and `~` at conf 41-81 because the box was
    holding a vertical display arrangement.

    Returns `[{"first": Word, "line": [Word, ...], "matched": n, "missing": [...]}]`.
    """
    tokens = _tokens(label)
    if not tokens:
        return []
    pool = list(words)
    candidates = find_word(pool, tokens[0], region=region)
    results: list[dict] = []
    for entry in candidates:
        x, y, width, height = entry.box
        tolerance = line_tolerance if line_tolerance is not None else max(6, height)
        line = [other for other in pool
                if other is not entry
                and abs((other.box[1] + other.box[3] // 2) - (y + height // 2)) <= tolerance
                and other.box[0] >= x]
        line.sort(key=lambda item: item.box[0])
        seen = {tokens[0]}
        missing = []
        for token in tokens[1:]:
            if any(token in item.word.lower() for item in line):
                seen.add(token)
            else:
                missing.append(token)
        results.append({"first": entry, "line": line, "line_words": [item.word for item in line],
                        "matched": len(seen), "missing": missing})
    results.sort(key=lambda item: (-item["matched"], -item["first"].conf))
    return [item for item in results if item["matched"] == len(tokens)]


def ocr_line(canvas, box: Sequence[int], *, scale: int = 3,
             scratch: Path | None = None) -> str:
    """One single-line read of a strip — only for a band whose text is known to be one line.

    `--psm 7` is the whole-frame-noise problem in reverse: it is right for one band (the panel's
    `Workspaces Applications Dec 21, 1:53PM` read cleanly this way on the 24.04 box) and wrong for
    a page.  It also mis-read a 14px section heading in the tests fixture — `Scrolling` came back
    as `ee` while `read_words` read it at conf 97 — so this is never the only witness that words
    are on screen.
    """
    import cv2

    x, y, width, height = (int(value) for value in box)
    crop = canvas[max(0, y):y + height, max(0, x):x + width]
    if crop.size == 0:
        return ""
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    found = _read_pass(gray, "line", scale=scale, min_conf=30, psm=7, scratch=scratch)
    return " ".join(entry.word for entry in sorted(found, key=lambda item: item.box[0]))
