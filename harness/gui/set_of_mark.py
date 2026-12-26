"""Set-of-Mark (SoM) UI element detection.

Uses OpenCV to detect UI elements in a screenshot, annotates them with
numbered IDs, and asks the configured vision LLM (harness.llm_client) to
identify which ID corresponds to a target element.  The coordinates are
then looked up from the element map.

This is more reliable than asking the LLM for raw coordinates, because
LLMs are good at identifying labeled elements but bad at precise
coordinate detection.
"""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Sequence

try:
    import cv2
    import numpy as np
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False


#: Colour+shape mark identities, for `mark_style="color"`.  Copied from the side project's sweep
#: (`~/ui_detect_eval/som_matrix.py`), where this arm was measured against three click-proven targets:
#: **4 of 5 picks opened the wanted panel**, against 1 of 5 for digit labels and a 0.10 chance baseline, and
#: the two picks that named the wrong id landed 82 px and 27 px away on the same control.  A colour survives
#: the vision encoder's patch averaging; a 10 px digit does not (OCR read-back of digit marks: 4 of 30).
#: Cost rises accordingly - 47-274 s and 5.4k-23.5k completion tokens per pick, against 2.8-30.6 s for a
#: numeric sheet - which is why the numeric style stays the default and colour marks are used where being
#: right is worth the wait.
MARK_PALETTE = (("red", (0, 0, 255)), ("green", (0, 255, 0)), ("blue", (255, 80, 80)),
                ("yellow", (0, 255, 255)), ("magenta", (255, 0, 255)), ("cyan", (255, 255, 0)),
                ("orange", (0, 140, 255)), ("white", (255, 255, 255)))
MARK_SHAPES = ("dot", "square", "ring")

#: How the model names these marks, measured: it said `blue rectangle` for a mark offered as `blue square`.
#: Accepting the synonyms is what makes the answer usable; falling back to the colour alone would click a
#: different mark (the blue *dot*), so an unrecognised shape word makes the answer ambiguous instead.
MARK_SHAPE_SYNONYMS = {"square": ("square", "rectangle", "box"),
                       "ring": ("ring", "circle", "outline", "hollow"),
                       "dot": ("dot", "point", "filled", "solid")}


def generate_set_of_mark(
    image_path: str | Path,
    output_path: str | Path | None = None,
    min_size: int = 10,
    max_ratio: float = 0.9,
    dilate_kernel: int = 7,
    dilate_iterations: int = 2,
    contour_mode: str = "external",
    max_area: int = 0,
    mark_style: str = "number",
    ocr_labels: bool = True,
) -> tuple[str, dict[int | str, tuple]]:
    """Detect UI elements via OpenCV and annotate them with identity marks.

    Returns (output_path, element_map) where element_map maps
    mark id -> (center_x, center_y, ocr_label, [x, y, w, h]) in pixel coordinates.
    The bounding box is kept because a wrong selection can only be diagnosed
    afterwards against the candidate geometry that was offered.

    The defaults reproduce what this function has always done, and the measured
    consequence of them is worth stating where they are set (see
    docs/gui-automation.md, "what segmentation actually offers"): on a 1920x1200
    Pop!_OS 22.04 frame this configuration produces 66 candidates and **zero** of
    them inside the top bar or any other UI chrome, because a 7x7 dilation run
    twice welds a window's chrome to its surroundings and `RETR_EXTERNAL` then
    reports only the welded outline.  Widening the contour mode alone gives 524
    candidates and still nothing in the chrome, so the dilation is the limiter.
    One pass of a 3x3 kernel with `RETR_LIST` gives 578 candidates with 12 inside
    the top bar, and two of those were proven clickable by a click oracle (the
    left label opened the overview; the far-right icon opened a 323x289 menu).
    Those values are not the defaults here because changing them changes what the
    existing suite sees; the knobs exist so a comparison can be run and measured.

    `mark_style` decides how a candidate identifies itself, and this is not a
    cosmetic knob - it is the single biggest measured effect on whether a vision
    model can use the sheet at all.  ``"number"`` is what has always been drawn:
    a 0.45-scale digit, about 10 px tall.  Read back by OCR, 4 of 30 such labels
    come back; scored on three click-proven targets, arms that label marks with
    digits answered the id 0-1 times out of 3 against a 0.10 chance baseline, i.e.
    they were guessing, because a 10 px glyph is about a third of one ~28 px
    vision patch.  ``"color"`` labels each mark with a **colour and a shape**
    (red/green/blue/yellow/magenta/cyan/orange/white x dot/square/ring), 24 unique
    ids drawn at the mark itself: **4 of 5 picks opened the wanted panel**, against
    1 of 5 for digits, and the two picks that named the wrong id landed 82 px and
    27 px away on the *same control*.  Cost rises too - 47-274 s and 5.4k-23.5k
    completion tokens per pick, against 2.8-30.6 s for a plain numeric sheet - so
    colour marks are for the calls where being right matters, not for every click.
    A coarse grid also localises well (2/2 correct against 0.01 chance) but its
    160 px cell is the wrong click point, which is why nothing here offers cells.

    `ocr_labels`: one tesseract subprocess per candidate, ~6 s on a full desktop
    frame.  Kept when the labels are drawn on the sheet (they help a human read
    the bundle), and worth disabling when they are not, which is what the side
    project's timing showed.
    """
    if not HAS_CV2:
        raise RuntimeError("opencv-python not installed")

    img = cv2.imread(str(image_path))
    if img is None:
        raise FileNotFoundError(f"Could not load {image_path}")

    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, threshold1=50, threshold2=150)
    # Larger kernel to group checkmark + adjacent text into one bounding box.
    kernel = np.ones((dilate_kernel, dilate_kernel), np.uint8)
    dilated = cv2.dilate(edges, kernel, iterations=dilate_iterations)
    contours, _ = cv2.findContours(
        dilated,
        {"external": cv2.RETR_EXTERNAL, "list": cv2.RETR_LIST,
         "tree": cv2.RETR_TREE}[contour_mode],
        cv2.CHAIN_APPROX_SIMPLE,
    )

    # Gather valid bounding boxes.
    ui_rects = []
    for cnt in contours:
        x, y, bw, bh = cv2.boundingRect(cnt)
        if min_size < bw < (w * max_ratio) and min_size < bh < (h * max_ratio):
            if max_area and bw * bh > max_area:
                # A cap on area is what keeps the offered set small enough to choose
                # from: unbounded, the largest candidates are whole windows.
                continue
            ui_rects.append([x, y, bw, bh])

    occupied = list(ui_rects)
    element_map: dict[Any, tuple] = {}

    if mark_style == "color":
        # No text on the sheet at all: the identity is the colour of the box plus the glyph drawn in it,
        # because that is the form the model can actually read (see MARK_PALETTE).  Ids cycle colour first,
        # then shape, so the first 8 marks are one colour each and the next 8 reuse the colours with a
        # different shape - 24 distinct identities before anything repeats.
        #
        # The glyph is only drawn when the shape is part of the id.  Measured on the About page's Device name
        # row (26.04, run 20261223T170356Z-f55d7c): three candidates were offered, all with colour-only ids
        # (red, green, blue), and the model answered **"green rectangle"** for the pencil.  Filling a dot into
        # every colour-only mark had put a solid shape inside a rectangle outline and invited a shape word that
        # was not part of any offered id, and the strict synonym rule then discarded a correct answer.
        id_slots = len(MARK_PALETTE) * len(MARK_SHAPES)
        if len(ui_rects) > id_slots:
            # Two marks with the same colour+shape is not a sheet, it is a coin flip: the model's answer would
            # resolve to whichever geometry happens to be first.  Icons are small, so the smallest candidates
            # are the ones worth offering, and the drop is printed rather than silent.
            dropped = len(ui_rects) - id_slots
            ui_rects = sorted(ui_rects, key=lambda rect: rect[2] * rect[3])[:id_slots]
            print(f"[set_of_mark] {dropped} candidate(s) dropped to keep {id_slots} unique colour+shape ids",
                  flush=True)
        for index, rect in enumerate(ui_rects, start=1):
            bx, by, bw, bh = rect
            name, rgb = MARK_PALETTE[(index - 1) % len(MARK_PALETTE)]
            shape = MARK_SHAPES[(index - 1) // len(MARK_PALETTE)]
            element_id = name if shape == "dot" else f"{name} {shape}"
            cv2.rectangle(img, (bx, by), (bx + bw, by + bh), rgb, 2)
            radius = max(4, min(bw, bh) // 2)
            if shape == "square":
                cv2.rectangle(img, (bx + bw // 2 - radius, by + bh // 2 - radius),
                              (bx + bw // 2 + radius, by + bh // 2 + radius), rgb, -1)
            elif shape == "ring":
                cv2.circle(img, (bx + bw // 2, by + bh // 2), radius, rgb, 2)
            else:
                # A colour-only id: the coloured outline *is* the identity, so nothing else is drawn in it
                # unless the palette has already been used up and a second glyph is needed to tell them apart.
                if len(ui_rects) > len(MARK_PALETTE):
                    cv2.circle(img, (bx + bw // 2, by + bh // 2), max(2, radius // 2), rgb, -1)
            label_text = ocr_element_text(image_path, (bx, by, bw, bh)).strip()[:20] if ocr_labels else ""
            element_map[element_id] = (bx + bw // 2, by + bh // 2, label_text, [bx, by, bw, bh])
        if output_path is None:
            output_path = str(image_path).replace(".", "_som.")
        cv2.imwrite(str(output_path), img)
        return str(output_path), element_map

    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = 0.4
    thickness = 1
    element_id = 1

    for rect in ui_rects:
        bx, by, bw, bh = rect
        cv2.rectangle(img, (bx, by), (bx + bw, by + bh), (0, 255, 0), 1)

        text_str = str(element_id)
        (tw, th), baseline = cv2.getTextSize(text_str, font, font_scale, thickness)

        candidates = [
            (bx, by + bh + th + 4, [bx, by + bh + 4 - th, tw, th + baseline]),
            (bx, by - 4, [bx, by - 4 - th, tw, th + baseline]),
            (bx + bw + 4, by + (bh + th) // 2, [bx + bw + 4, by + (bh - th) // 2, tw, th + baseline]),
            (bx - tw - 4, by + (bh + th) // 2, [bx - tw - 4, by + (bh - th) // 2, tw, th + baseline]),
        ]

        chosen_pos = None
        for text_x, text_y, text_rect in candidates:
            if (text_rect[0] < 0 or text_rect[1] < 0 or
                    text_rect[0] + text_rect[2] > w or
                    text_rect[1] + text_rect[3] > h):
                continue
            collision = False
            for obstacle in occupied:
                if obstacle is rect:
                    continue
                # check_collision
                x1, y1, w1, h1 = text_rect
                x2, y2, w2, h2 = obstacle
                if not (x1 + w1 + 2 < x2 or x2 + w2 + 2 < x1 or y1 + h1 + 2 < y2 or y2 + h2 + 2 < y1):
                    collision = True
                    break
            if not collision:
                chosen_pos = (text_x, text_y)
                occupied.append(text_rect)
                break

        if not chosen_pos:
            chosen_pos = (bx + 2, by + th + 2)

        # OCR the element text for a label.
        label_text = ""
        if ocr_labels:
            label_text = ocr_element_text(image_path, (bx, by, bw, bh)).strip()[:20]

        cv2.putText(img, text_str, chosen_pos, font, font_scale, (0, 255, 0), thickness)

        # Draw label below the ID if OCR found text.
        if label_text:
            label_pos = (chosen_pos[0], chosen_pos[1] + th + 4)
            cv2.putText(img, label_text, label_pos, font, font_scale * 0.8, (255, 255, 0), thickness)

        center_x = bx + (bw // 2)
        center_y = by + (bh // 2)
        element_map[element_id] = (center_x, center_y, label_text, [bx, by, bw, bh])
        element_id += 1

    if output_path is None:
        output_path = str(image_path).replace(".", "_som.")
    cv2.imwrite(str(output_path), img)
    return str(output_path), element_map


def ocr_element_text(image_path: str, bbox: tuple) -> str:
    """Use tesseract to OCR text from a bounding box region."""
    if not HAS_CV2:
        return ""
    try:
        import subprocess
        import cv2
        img = cv2.imread(str(image_path))
        if img is None:
            return ""
        x, y, w, h = bbox
        pad = 4
        x1 = max(0, x - pad)
        y1 = max(0, y - pad)
        x2 = min(img.shape[1], x + w + pad)
        y2 = min(img.shape[0], y + h + pad)
        crop = img[y1:y2, x1:x2]
        crop_path = str(image_path).replace(".", "_crop.", 1)
        cv2.imwrite(crop_path, crop)
        result = subprocess.run(
            ["tesseract", crop_path, "stdout", "--psm", "7"],
            capture_output=True, text=True, timeout=10,
        )
        text = result.stdout.strip()
        try:
            os.remove(crop_path)
        except OSError:
            pass
        return text
    except Exception:
        return ""


def describe_elements(element_map: dict | None) -> list[dict]:
    """The candidate elements a Set-of-Mark sheet offered, JSON-friendly.

    Kept in the artifact next to the annotated sheet and the model's raw reply
    so a wrong selection is diagnosable later: it separates "the element the
    test needed was never a candidate" (a contour/grouping problem in this
    module) from "the model picked the wrong candidate" (a prompt/vision
    problem).  Accumulated across runs, those records are the corpus for
    tuning the detection stage - box sizes, the dilation that groups a
    checkmark with its text, the OCR labels drawn on the sheet.
    """
    described = []
    for element_id, entry in (element_map or {}).items():
        item = {"id": element_id, "center": [entry[0], entry[1]]}
        if len(entry) > 2:
            item["label"] = entry[2]
        if len(entry) > 3 and entry[3]:
            item["bbox"] = list(entry[3])
        described.append(item)
    return described


def ask_about_sheet(
    annotated_image_path: str,
    prompt: str,
    *,
    llm=None,
    options: dict | None = None,
    artifacts=None,
    item_id: str | None = None,
    phase: str = "detect",
    step: str = "som_element",
    target_element: str | None = None,
    candidates: list | None = None,
    active_image: str | Path | None = None,
    extra: dict | None = None,
) -> tuple[str | None, dict]:
    """One question about one annotated sheet: send it, archive everything, return the raw reply.

    This is the only place a sheet is put in front of a model, so the archiving rule has one home: the sheet,
    the image it was annotated from, the prompt, the candidates it was built from and the raw reply all go to
    the bundle whether or not the answer is usable.  A reply of `NONE` and a reply from a server that never
    saw the pixels look the same in a finished run unless the request itself is preserved.

    Returns ``(raw_reply, detection_record)``.  Never raises: a transport failure is reported in the record
    and returned as ``None``, because "no answer" is a result a caller can retry or route around, whereas an
    exception from a perception call would turn into a product verdict.
    """
    if llm is None:
        from ..llm_client import get_llm_client
        llm = get_llm_client()
    from ..artifacts import preserve_capture

    detection: dict[str, Any] = {
        "prompt": prompt,
        "target_element": target_element,
        "candidates": candidates,
        "response": None,
    }
    if extra:
        detection.update(extra)
    raw: str | None = None
    try:
        if llm.client and llm.model:
            raw = llm.send_message(prompt, [annotated_image_path], options)
            detection["response"] = raw
            detection["model"] = getattr(llm, "model", None)
        else:
            detection["error"] = "no LLM client/model available"
    except Exception as exc:  # noqa: BLE001 - a failed perception call is a result, not a verdict
        detection["response"] = raw
        detection["error"] = f"vlm call failed: {type(exc).__name__}: {exc}"
    try:
        preserve_capture(
            artifacts, item_id, phase, step,
            active=active_image, annotated=annotated_image_path,
            detection=detection,
        )
    except Exception as exc:  # noqa: BLE001 - archiving is bookkeeping, not a verdict
        # This function's contract is that a perception call never raises, and it did on 2026-12-24
        # when archiving was handed a `Screenshot` instead of a path.  Reported loudly, because a lost
        # artifact is a real loss; never propagated, because it must not become a product verdict.
        print(f"[som] archiving failed for {item_id}/{phase}/{step}: {type(exc).__name__}: {exc}",
              file=sys.stderr, flush=True)
    return raw, detection


#: How a caller asks for an answer this module can read.  Measured on the About page's Device name row
#: (26.04, run 20261223T170839Z-575caa): given free-form instructions, the model reasoned correctly - it
#: described the pencil as "a green square button containing a white icon ... consistent with a stylized
#: pencil" and concluded "green pencil" - but its reasoning also mentioned "the red box", and a substring
#: search over the whole reply found both ids and called the answer ambiguous.  So the reply is asked for in
#: two parts: reasoning, then a final `PICK:` line, and only that line is parsed.
PICK_INSTRUCTION = ("Reply in two parts: one short sentence of reasoning, then a final line exactly "
                    "`PICK: <colour>` (or `PICK: <colour> <shape>` if a shape was offered), or `PICK: NONE`.")


def answer_segment(raw: str | None, marker: str = "pick:") -> str:
    """The part of a reply that states the answer: text after the last `marker`, else the whole reply.

    Parsing only the answer is what makes a reasoning model usable here.  Its reasoning names other elements
    on purpose ("the red box is the value, so it is not this"), and a parser that reads the whole reply as an
    answer throws away a correct pick - measured, exactly that happened before this function existed.

    `marker` is the word the prompt told the model to end with: `PICK:` for a choice between marks, `TEXT:`
    for a transcription (see `locate.transcribe_with_model`), whose answer is a sentence rather than an id.
    """
    if not raw:
        return ""
    at = raw.lower().rfind(marker)
    if at >= 0:
        return raw[at + len(marker):].strip()
    # No PICK line: fall back to the last non-empty line, which is where a stated conclusion goes.
    lines = [line.strip() for line in raw.strip().splitlines() if line.strip()]
    return lines[-1] if lines else ""


def parse_number_answer(raw: str | None) -> tuple[int | None, str | None]:
    """Read a mark number out of a reply.  Returns ``(id, note)``; the note explains a non-answer.

    Deliberately narrow.  A reply of "box 12 looks like a pencil, so 12" resolves to 12, and "NONE" resolves
    to nothing, but a reply containing several different numbers is reported as ambiguous rather than resolved
    by the first digit in the string - a guess here looks exactly like a successful locate in the bundle.
    """
    if not raw:
        return None, "no reply"
    stripped = answer_segment(raw)
    direct = re.fullmatch(r"(?:id\s*)?#?\s*(\d+)\.?", stripped, re.IGNORECASE)
    if direct:
        return int(direct.group(1)), None
    if re.search(r"\bnone\b", stripped, re.IGNORECASE):
        return None, "model replied NONE"
    numbers = re.findall(r"\d+", stripped)
    if len(numbers) == 1:
        return int(numbers[0]), None
    if not numbers:
        return None, f"no id in reply: {stripped[:120]!r}"
    return None, f"ambiguous reply, {len(numbers)} ids: {numbers}"


def parse_mark_answer(raw: str | None, ids: Sequence[str]) -> tuple[str | None, str | None]:
    """Read a colour+shape mark out of a reply, against the ids that were actually offered.

    Returns ``(id, note)``.  Two measured behaviours are handled here rather than hoped away:

    * the model does not use our shape vocabulary - measured, it answered `blue rectangle` for a mark offered
      as `blue square` - so MARK_SHAPE_SYNONYMS are accepted;
    * a shape word is only treated as discriminating when another offered id actually carries that shape.
      When the colour is unique among the ids, the word describes the drawn box, and rejecting the answer
      throws away a correct pick (measured on the About page's pencil: ids `red`/`green`/`blue`, reply
      `green rectangle`, and the green box was the icon).
    """
    if not raw:
        return None, "no reply"
    answer = answer_segment(raw)
    lowered = answer.lower()
    if not lowered:
        return None, "no reply"
    if re.search(r"\bnone\b", lowered):
        return None, "model replied NONE"

    def shape_siblings(colour: str) -> list[str]:
        """Other offered ids that share this colour and add a shape word to it."""
        return [other for other in ids if len(other.split()) > 1 and other.split()[0] == colour]

    # Longest key first, so "red square" is not read as "red".
    matches = []
    for key in sorted(ids, key=len, reverse=True):
        words = key.split()
        if words[0] not in lowered:
            continue
        if len(words) == 1:
            # A colour-only id.  A shape word in the reply only matters if another offered id has that colour
            # plus a shape - then guessing wrong clicks a different mark, which is what the side project
            # measured ("blue rectangle" for a mark offered as `blue square`).  When the colour is unique among
            # the offered ids, no other id can be what the shape word refers to: the word describes the drawn
            # box, and the answer stands.  Measured on the About page's Device name row (26.04, run
            # 20261223T170356Z-f55d7c): ids were `red`, `green`, `blue`, the pencil sat in the green box at
            # x=3829-3845, and the model answered **"green rectangle"** - a strict shape rule threw away a
            # correct pick and the loop fell back to geometry that aimed at the row's value text instead.
            siblings = shape_siblings(words[0])
            if siblings:
                shape_words = [word for sibling in siblings
                               for word in (sibling.split()[1],
                                           *MARK_SHAPE_SYNONYMS.get(sibling.split()[1], ()))]
                if any(word in lowered for word in shape_words):
                    continue
        else:
            shape = words[1]
            if not any(word in lowered for word in MARK_SHAPE_SYNONYMS.get(shape, (shape,))):
                continue
        matches.append(key)
    exact_shape = [key for key in matches if len(key.split()) > 1]
    if len(matches) == 1:
        return matches[0], None
    if not matches:
        colours = [name for name, _ in MARK_PALETTE if name in lowered]
        if len(colours) == 1:
            return None, f"colour {colours[0]!r} named without a usable shape: {answer[:120]!r}"
        return None, (f"no offered id found in the answer {answer[:120]!r} "
                      f"(full reply: {raw[:160]!r})")
    # "red square" and "red ring" both matched only if the reply is rambling; prefer the one whose
    # shape word the model actually used, and refuse rather than pick between two colours.
    if exact_shape and len({key.split()[0] for key in exact_shape}) == 1:
        return exact_shape[0], f"several ids matched, using the shape-qualified one: {matches}"
    return None, f"ambiguous answer {matches}: {answer[:120]!r} (full reply: {raw[:160]!r})"


def ask_vlm_for_element(
    annotated_image_path: str,
    target_description: str,
    llm=None,
    options: dict | None = None,
    artifacts=None,
    item_id: str | None = None,
    phase: str = "detect",
    step: str = "som_element",
    candidates: list | None = None,
    active_image: str | Path | None = None,
) -> int | None:
    """Ask the configured VLM which numbered ID corresponds to the target element.

    ``llm`` is any object with ``model``/``client`` attrs and a
    ``send_message(content, images)`` method (see harness.llm_client); it knows
    nothing about which provider is behind it. Defaults to the provider selected
    in config.json. ``options`` is the per-request passthrough from the caller's
    retry loop (see ``llm_client.retry_options``).

    Given ``artifacts``/``item_id``, everything this question was built from is
    preserved by :func:`harness.artifacts.preserve_capture`: the annotated sheet
    the model was shown, the ``active_image`` that sheet was annotated from, the
    ``candidates`` it was offered (see :func:`describe_elements`) and its raw
    reply.
    """
    if llm is None:
        from ..llm_client import get_llm_client
        llm = get_llm_client()

    # The target has to be *in* the question.  This prompt used to be fixed text asking "which element is
    # currently selected or highlighted (checkmark, different color, or bold text)", with `target_description`
    # accepted and then never used - so the function could answer the one radio-group question it was written
    # for and nothing else.  Asking it to "find the edit icon on this row" produced an answer about a
    # highlighted element, which is how a locator that looked available turned out not to be one.
    prompt = ("This screenshot has green numbered boxes around UI elements. Find the ONE element matching this "
              f"description: {target_description}. If no box matches, reply NONE. Reply with the green ID "
              "number alone, or NONE.")
    raw, detection = ask_about_sheet(
        annotated_image_path, prompt,
        llm=llm, options=options, artifacts=artifacts, item_id=item_id,
        phase=phase, step=step, target_element=target_description,
        candidates=candidates, active_image=active_image,
    )
    element_id, note = parse_number_answer(raw)
    if note:
        detection["parse"] = note
        from ..artifacts import preserve_capture

        preserve_capture(
            artifacts, item_id, phase, f"{step}_parse",
            active=active_image, annotated=annotated_image_path,
            detection=detection,
        )
    return element_id


def detect_element_coords(
    image_path: str | Path,
    target_description: str,
    *,
    llm=None,
    min_size: int = 10,
    options: dict | None = None,
    artifacts=None,
    item_id: str | None = None,
    phase: str = "detect",
    step: str = "som_element",
) -> tuple[float, float] | None:
    """Full pipeline: detect elements, annotate, ask VLM, return normalized coords.

    ``llm`` is a configured LLM client (see harness.llm_client); when
    omitted, the provider selected in config.json is used. ``options`` carries
    the caller's per-request patience (see ``llm_client.retry_options``).
    ``artifacts``/``item_id`` preserve the annotated sheet and the model's raw
    reply in the run bundle.

    Returns (x, y) in 0-1 range, or None if detection fails.
    """
    img = cv2.imread(str(image_path)) if HAS_CV2 else None
    if img is None:
        return None
    h, w = img.shape[:2]

    som_path, element_map = generate_set_of_mark(image_path)
    if not element_map:
        # A blank candidate set is a result worth keeping: it is how a
        # segmentation failure becomes visible later instead of looking like
        # the model was never asked.
        from ..artifacts import preserve_capture

        preserve_capture(
            artifacts, item_id, phase, f"{step}_none",
            active=image_path,
            detection={
                "target_element": target_description,
                "candidates": [],
                "error": "Set-of-Mark found no UI elements to annotate",
            },
        )
        return None

    candidates = describe_elements(element_map)
    selected_id = ask_vlm_for_element(
        som_path, target_description, llm=llm, options=options,
        artifacts=artifacts, item_id=item_id, phase=phase, step=step,
        candidates=candidates, active_image=image_path,
    )
    if selected_id is None or selected_id not in element_map:
        return None

    entry = element_map[selected_id]
    cx, cy = entry[0], entry[1]
    coords = (cx / w, cy / h)
    # Record the pick in the same step family as the sheet and the reply, so a
    # later pass can pair the candidate geometry with the coordinate it led to.
    from ..artifacts import preserve_capture

    preserve_capture(
        artifacts, item_id, phase, f"{step}_pick",
        detection={
            "selected_id": selected_id,
            "candidate": next((c for c in candidates if c["id"] == selected_id), None),
            "coords_normalized": [coords[0], coords[1]],
        },
    )
    return coords
