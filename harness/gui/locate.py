"""Locate a control that OCR cannot name, and stop only when something proves the aim was right.

An editable COSMIC row carries a **pencil**: no word on the screen says "edit", so no word search can find
it.  The first answer to that was pure geometry - runs of ink columns to the right of the row's value - and it
worked, but it replaced a perception problem with an image-processing hack and only ever finds *something
that is not background*.  This module is the intended route: OpenCV proposes candidates, the multimodal model
chooses between them by a mark it can actually read, and the caller's own witness decides whether the loop
continues.  It is a loop, not a single call, because both halves fail in measurable ways:

* **too few candidates** - the segmentation finds nothing in the region, so the model is asked for an *anchor*
  instead of a target: the exact text nearest the control.  OCR then looks for that specific string, which is
  far more unique than whatever words happened to be on the row;
* **too many candidates** - OCR reads several things that could be the target, so the model is asked which one
  sits on the control, and its answer (a colour+shape mark) is turned back into geometry;
* **a wrong pick** - the aim is added to `excluded` and the question is asked again without it.

Three measured facts from `~/ui_detect_eval` decide the details, and they are the reason this file looks the
way it does (see FINDINGS.md #10-#13 and RESULTS.md #17-#18):

1. A 7x7 dilation run twice with `RETR_EXTERNAL` produces 66 candidates on a 1920x1200 frame and **zero**
   inside UI chrome; a 3x3 kernel once with `RETR_LIST` gives 578 with 12 inside the top bar, two of which a
   click oracle proved clickable.  So the region pass here uses 3x3 / 1 iteration / `list`.
2. Marks labelled with digits at 0.4 scale are read back by OCR **4 times in 30**, and arms that offered digit
   ids scored 0-1 of 3 by *effect* against a 0.10 chance baseline - they were guessing.  Colour+shape ids
   scored 3/3 and 4/5 in two replications.  So the default mark style here is `"color"`.
3. A pick is scored by the effect of its click near the aim, not by IoU against a known box: two picks that
   named the wrong id landed 82 px and 27 px away **on the same control**, which is a hit for clicking and a
   miss for IoU.  So the caller supplies `verify`, and IoU is never the stop condition.

Cost is real and is printed: a colour-mark sheet costs 47-274 s and 5.4k-23.5k completion tokens per pick,
against 2.8-30.6 s for a numeric sheet.  That is why `max_model_calls` defaults to 2 and why a caller that
already has a proven geometric locator should pass it in as the fallback rather than reaching for the model
first on every click.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable, Sequence

from .driver import scratch_dir
from .ocr import OcrUnavailable, read_words
from .set_of_mark import (
    PICK_INSTRUCTION,
    answer_segment,
    ask_about_sheet,
    describe_elements,
    generate_set_of_mark,
    parse_mark_answer,
)

__all__ = [
    "region_candidates",
    "name_candidates_with_ocr",
    "choose_with_model",
    "ask_anchor_with_model",
    "locate",
]


def region_candidates(
    frame,
    region: Sequence[int],
    *,
    min_size: int = 6,
    max_side: int = 120,
    dilate_kernel: int = 3,
    dilate_iterations: int = 1,
    contour_mode: str = "list",
    max_area: int = 0,
    scratch_tag: str = "region",
) -> tuple[list[dict[str, Any]], str]:
    """Segmented candidates inside one frame box, in **frame** coordinates.

    Returns ``(candidates, annotated_sheet_path)``.  The crop is segmented rather than the whole desktop:
    on a full frame the 3x3/`list` settings that make chrome visible also produce 578 candidates, and a sheet
    with that many marks is both slower and harder for a model to use than a sheet with the 3-12 things on one
    row.  Boxes are translated back by the crop origin so the click lands where the model pointed.

    `max_side` drops boxes bigger than an icon-sized control, which is what keeps a paragraph of body text or
    a whole card from being offered as "the edit affordance".
    """
    import cv2

    from ..cosmic.rows import crop_box

    crop = crop_box(frame, region)
    if crop is None or not crop.size:
        return [], ""
    origin_x, origin_y = max(0, int(region[0])), max(0, int(region[1]))
    source = Path(scratch_dir()) / f"locate-{scratch_tag}-{int(time.time() * 1000)}.png"
    cv2.imwrite(str(source), crop)
    sheet = str(source).replace(".png", "_som.png")
    marked, element_map = generate_set_of_mark(
        str(source), sheet,
        min_size=min_size, max_ratio=0.9,
        dilate_kernel=dilate_kernel, dilate_iterations=dilate_iterations,
        contour_mode=contour_mode, max_area=max_area or max_side * max_side,
        mark_style="color", ocr_labels=False,
    )
    # The area cap is applied inside `generate_set_of_mark`, before marks are assigned.  It has to be: a
    # candidate removed *after* annotation leaves its mark on the sheet, and the model can then answer with an
    # id that was never offered, which reads as a bad model answer instead of a filtered candidate.
    candidates = []
    for element_id, entry in element_map.items():
        x, y, _label, box = entry
        candidates.append({
            "id": element_id,
            "x": x + origin_x,
            "y": y + origin_y,
            "box": [box[0] + origin_x, box[1] + origin_y, box[2], box[3]],
        })
    # Left-to-right, so a caller's fallback order is the order a person would read the row.
    candidates.sort(key=lambda item: item["x"])
    return candidates, marked


def name_candidates_with_ocr(frame, candidates: list[dict[str, Any]], *, pad: int = 40) -> int:
    """Attach the nearest readable words to each candidate, and return how many candidates got a name.

    This is the check that decides whether OCR alone is enough.  A candidate with no words near it is exactly
    the interesting case for a model (an icon), while a candidate whose neighbour reads `pop-os` is one the
    harness could have found without a model at all.  The count is what the loop branches on: 0 named means
    "OCR cannot help here", and many named with the same neighbour text means "OCR is ambiguous, ask the model
    which box is on the control".
    """
    from ..cosmic.rows import crop_box

    named = 0
    for candidate in candidates:
        box = candidate["box"]
        wide = [box[0] - pad, box[1] - pad, box[2] + 2 * pad, box[3] + 2 * pad]
        crop = crop_box(frame, wide)
        if crop is None or not crop.size:
            candidate["near_words"] = []
            continue
        try:
            words = read_words(crop)
        except OcrUnavailable as error:
            print(f"  [locate] OCR unavailable while naming candidates: {error}", flush=True)
            candidate["near_words"] = []
            continue
        candidate["near_words"] = [entry.word for entry in words][:8]
        if candidate["near_words"]:
            named += 1
    return named


def choose_with_model(
    sheet_path: str,
    target_description: str,
    candidates: list[dict[str, Any]],
    *,
    llm=None,
    options: dict | None = None,
    artifacts=None,
    item_id: str | None = None,
    phase: str = "locate",
    step: str = "som_choose",
    active_image: str | Path | None = None,
    extra_context: str = "",
) -> dict[str, Any]:
    """Ask the model which marked candidate matches `target_description`.

    Returns ``{"candidate": dict | None, "reply": str | None, "note": str | None}``.  The ids offered are the
    marks actually drawn on the sheet - if a candidate was filtered out of the sheet, its id is not offered.
    """
    ids = [candidate["id"] for candidate in candidates]
    prompt = (
        "This is a crop of one row of a settings window. Coloured boxes mark candidate elements; each box's "
        "identity is its colour, and if it has a shape drawn inside it, that shape: "
        f"{', '.join(ids)}. {extra_context}"
        f"Which ONE of these boxes is: {target_description}? " + PICK_INSTRUCTION
    )
    raw, detection = ask_about_sheet(
        sheet_path, prompt,
        llm=llm, options=options, artifacts=artifacts, item_id=item_id,
        phase=phase, step=step, target_element=target_description,
        candidates=describe_elements({candidate["id"]: (candidate["x"], candidate["y"], "",
                                                        candidate["box"])
                                     for candidate in candidates}),
        active_image=active_image,
        extra={"mark_style": "color", "ids_offered": ids},
    )
    chosen_id, note = parse_mark_answer(raw, ids)
    if chosen_id is None:
        return {"candidate": None, "reply": raw, "note": note or "no match"}
    for candidate in candidates:
        if candidate["id"] == chosen_id:
            return {"candidate": candidate, "reply": raw, "note": None}
    return {"candidate": None, "reply": raw, "note": f"reply named {chosen_id!r}, not on the sheet"}


def ask_anchor_with_model(
    sheet_path: str,
    target_description: str,
    *,
    llm=None,
    options: dict | None = None,
    artifacts=None,
    item_id: str | None = None,
    phase: str = "locate",
    step: str = "som_anchor",
    active_image: str | Path | None = None,
) -> list[str]:
    """When segmentation offers nothing, ask the model for the **text next to** the control.

    This is the other half of OCR and the model helping each other.  The model is bad at coordinates and good
    at reading a screen, so instead of asking it where the pencil is, the loop asks what words sit beside it -
    then OCR looks for those exact words, which is a much more unique target than whatever happened to be
    legible on the row.  Returns up to three words, most-likely-anchor first, or an empty list.
    """
    prompt = (
        "This is a screenshot of a settings window. Somewhere on it there is: "
        f"{target_description}. Do not give coordinates. Instead, name the exact **text** of the label "
        "or value that is closest to it, on the same row - up to 3 words, most important word first. "
        "Reply in two parts: one short sentence of reasoning, then a final line exactly `PICK: <words>`, "
        "or `PICK: NONE` if you cannot see it."
    )
    raw, _detection = ask_about_sheet(
        sheet_path, prompt,
        llm=llm, options=options, artifacts=artifacts, item_id=item_id,
        phase=phase, step=step, target_element=target_description,
        active_image=active_image, extra={"purpose": "anchor for OCR"},
    )
    # Same rule as the mark answer: read what it concluded, not what it reasoned about on the way there.
    answer = answer_segment(raw)
    if not answer or "none" in answer.lower():
        return []
    return [word for word in answer.replace(",", " ").split() if word][:3]


def transcribe_with_model(
    sheet_path: str,
    what: str,
    *,
    llm=None,
    options: dict | None = None,
    artifacts=None,
    item_id: str | None = None,
    phase: str = "detect",
    step: str = "som_transcribe",
    active_image: str | Path | None = None,
    extra_context: str = "",
) -> dict[str, Any]:
    """Ask the model to **transcribe** a picture instead of locating something in it.

    This exists because tesseract has a floor on text height that a panel strip crosses.  Measured on the
    archived 26.04 crop of the top panel (`items/time.twenty_four_hour_everywhere/verify/014-top-band-strip.png`,
    2560x40 at scale 100 %): every reading of it is noise - `=`/`-`/`~` runs at up-scales 3, 4, 6 and 8,
    psm 6, 7 and 11, normal and inverted, with and without a border - while the same crop at 3x is plainly
    `Dec 25, 7:58 PM` to a viewer.  A clock the harness cannot read is a tooling gap; the same crop read by
    the model that already picks marked candidates gives the reading the verdict needs.

    Returns ``{"text": str | None, "note": str | None, "reply": str | None}``.  Never raises: a perception
    failure has to come back as a missing reading, not as a product verdict.
    """
    prompt = (
        f"This image is a crop of {what}. Transcribe the visible text character for character, in reading "
        "order, exactly as it is drawn - do not correct spelling, do not describe icons or colours, and do "
        "not invent text that is not legible. Numbers and punctuation matter: a clock's digits, colon and "
        "AM/PM are the whole point of the reading. "
        f"{extra_context}"
        "Reply in two parts: one short sentence of reasoning, then a final line exactly `TEXT: <transcription>`, "
        "or `TEXT: NONE` if nothing is legible."
    )
    raw, _detection = ask_about_sheet(
        sheet_path, prompt,
        llm=llm, options=options, artifacts=artifacts, item_id=item_id,
        phase=phase, step=step, target_element=what,
        active_image=active_image, extra={"purpose": "transcription"},
    )
    answer = answer_segment(raw, marker="text:")
    if not answer or answer.strip().upper().startswith("NONE"):
        return {"text": None, "note": "no transcription" if not answer else "the model read nothing",
                "reply": raw}
    return {"text": answer.strip(), "note": None, "reply": raw}


def locate(
    frame,
    frame_path: "str | Path",
    target_description: str,
    *,
    region: Sequence[int],
    verify: Callable[[int, int], tuple[bool, dict[str, Any]]],
    fallback: Sequence[tuple[str, int, int]] = (),
    llm=None,
    options: dict | None = None,
    artifacts=None,
    item_id: str | None = None,
    phase: str = "locate",
    step: str = "affordance",
    max_model_calls: int = 2,
    max_rounds: int = 3,
    extra_context: str = "",
) -> dict[str, Any]:
    """Find and *prove* an aim for `target_description` inside `region`.

    `verify(x, y)` performs the action (usually a click) and reports ``(ok, detail)``; it is the only stop
    condition, because an aim that lands on the right control is defined by what it does.  A failed aim is
    excluded and the question is asked again - that is what makes this a check/test/re-check loop rather than
    a single guess.

    Order of attempts, and why:

    1. **OCR-named geometry** - if the segmentation produced exactly one candidate and OCR can name what is
       beside it, no model call is spent;
    2. **model over marks** - colour+shape marks (measured 4/5 by effect, digits 1/5);
    3. **model for an anchor, then OCR** - used when segmentation finds nothing;
    4. **`fallback` points supplied by the caller** - a proven geometric locator (for example an ink-run scan),
       tried last so the model gets first chance and the fallback still keeps the item runnable when the
       endpoint is down.

    Returns a record with `aim`, `source`, `rounds` (one entry per attempt, with the reply and the verify
    detail) and `candidates`.  Never raises.
    """
    # A capture travels through this package as a `Screenshot`, because that is what `_shoot` and the
    # capture backends return, and a caller naturally hands on what it was given.  `str()` of it is a
    # dataclass repr and `Path()` of it is a TypeError, so the path is taken once here.  Measured
    # 2026-12-24: `probes/display_rearrange_drag.py` passed the screenshot it had been given, the
    # archiving call inside `ask_about_sheet` raised
    # `TypeError: ... not 'Screenshot'`, and a function documented as "Never raises" ended the run.
    frame_path = getattr(frame_path, "path", frame_path)
    rounds: list[dict[str, Any]] = []
    excluded: list[list[int]] = []
    model_calls = 0
    candidates: list[dict[str, Any]] = []
    sheet = ""

    def already_excluded(candidate: dict[str, Any]) -> bool:
        box = candidate["box"]
        return any(box[0] < spot[2] and box[0] + box[2] > spot[0] for spot in excluded)

    for attempt in range(max_rounds):
        candidates, sheet = region_candidates(
            frame, region, scratch_tag=f"{step}-r{attempt}")
        candidates = [item for item in candidates if not already_excluded(item)]
        named = name_candidates_with_ocr(frame, candidates)
        record: dict[str, Any] = {
            "round": attempt,
            "region": [int(value) for value in region],
            "candidates": [{"id": item["id"], "x": item["x"], "y": item["y"],
                            "box": item["box"], "near_words": item.get("near_words", [])}
                           for item in candidates],
            "ocr_named": named,
            "aim": None,
            "source": None,
            "verify": None,
        }
        rounds.append(record)

        ordered: list[tuple[str, dict[str, Any]]] = []
        if candidates:
            if len(candidates) == 1 and named == 1:
                ordered.append(("ocr+geometry", candidates[0]))
            elif model_calls < max_model_calls:
                model_calls += 1
                choice = choose_with_model(
                    sheet, target_description, candidates,
                    llm=llm, options=options, artifacts=artifacts, item_id=item_id,
                    phase=phase, step=f"{step}-{attempt}", active_image=frame_path,
                    extra_context=extra_context,
                )
                record["reply"] = choice["reply"]
                if choice["note"]:
                    record["model_note"] = choice["note"]
                if choice["candidate"] is not None:
                    ordered.append(("model", choice["candidate"]))
                # The model may name the colour of a box that is not the caller's idea of the control at all,
                # so the caller's own points still get their turn below rather than the round ending here.
        else:
            # Too few candidates: let the model tell OCR what to look for, then re-aim relative to it.
            if model_calls < max_model_calls:
                model_calls += 1
                anchors = ask_anchor_with_model(
                    sheet or str(frame_path), target_description,
                    llm=llm, options=options, artifacts=artifacts, item_id=item_id,
                    phase=phase, step=f"{step}-anchor-{attempt}", active_image=frame_path,
                )
                record["anchors"] = anchors
                from ..cosmic.rows import crop_box

                crop = crop_box(frame, region)
                if crop is not None and crop.size:
                    origin_x, origin_y = max(0, int(region[0])), max(0, int(region[1]))
                    for word in anchors:
                        try:
                            found = [entry for entry in read_words(crop)
                                     if word.lower() in entry.word.lower()]
                        except OcrUnavailable as error:
                            record["anchor_ocr"] = f"unavailable: {error}"
                            found = []
                        if found:
                            hit = found[0]
                            ordered.append(("anchor+ocr", {
                                "id": f"anchor:{word}",
                                "x": origin_x + hit.box[0] + hit.box[2] + 24,
                                "y": origin_y + hit.box[1] + hit.box[3] // 2,
                                "box": [origin_x + hit.box[0], origin_y + hit.box[1],
                                        hit.box[2] + 48, hit.box[3]],
                            }))
                            break
                        record["anchor_ocr"] = f"none of {anchors} was readable in the region"

        for source, candidate in ordered:
            ok, detail = verify(int(candidate["x"]), int(candidate["y"]))
            record["aim"] = [int(candidate["x"]), int(candidate["y"])]
            record["source"] = source
            record["verify"] = {"ok": ok, **detail}
            if ok:
                return {"aim": record["aim"], "source": source, "rounds": rounds,
                        "model_calls": model_calls,
                        "candidates": [{"id": item["id"], "x": item["x"], "y": item["y"]}
                                       for item in candidates],
                        "note": None}
            excluded.append([int(candidate["x"]) - 6, int(candidate["y"]) - 6, 12, 12])

        if not candidates:
            # A segmentation that offered nothing cannot be re-asked usefully, and this is measured, not
            # hypothetical: on 10.17.90.120 (24.04) the About row's search band was 12 px tall - the height
            # inherited from a 7 px OCR word box - and the pencil is 14 px tall, so it could not be segmented
            # in that region at all (run 20261223T172003Z-0db875 and the 24.04 run that followed it: 0
            # candidates in the original region, 2 after one widening, and the model then named the pencil
            # exactly, x=3303 against the measured ink at x=3297-3309).  So the *region* is what gets fixed
            # here, before the next question, rather than asking the same question of the same crop.
            region = [max(0, int(region[0]) - 40), max(0, int(region[1]) - 8),
                      int(region[2]) + 80, int(region[3]) + 16]

        if attempt + 1 < max_rounds and fallback:
            # Spend the caller's proven points before the last model call: they are free, and one of them
            # succeeding means the model never had to be asked again.
            for note, x, y in list(fallback):
                ok, detail = verify(int(x), int(y))
                rounds.append({"round": attempt, "fallback": note, "aim": [int(x), int(y)],
                               "source": "fallback", "verify": {"ok": ok, **detail}})
                if ok:
                    return {"aim": [int(x), int(y)], "source": f"fallback:{note}", "rounds": rounds,
                            "model_calls": model_calls,
                            "candidates": [{"id": item["id"], "x": item["x"], "y": item["y"]}
                                           for item in candidates],
                            "note": None}
            fallback = ()

    return {"aim": None, "source": None, "rounds": rounds, "model_calls": model_calls,
            "candidates": [{"id": item["id"], "x": item["x"], "y": item["y"]} for item in candidates],
            "note": f"no aim verified in {max_rounds} round(s) with {model_calls} model call(s)"}
