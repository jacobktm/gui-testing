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
import time
from pathlib import Path
from typing import Any

try:
    import cv2
    import numpy as np
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False


def generate_set_of_mark(
    image_path: str | Path,
    output_path: str | Path | None = None,
    min_size: int = 10,
    max_ratio: float = 0.9,
    dilate_kernel: int = 7,
    dilate_iterations: int = 2,
    contour_mode: str = "external",
    max_area: int = 0,
) -> tuple[str, dict[int, tuple]]:
    """Detect UI elements via OpenCV and annotate with numbered IDs.

    Returns (output_path, element_map) where element_map maps
    ID -> (center_x, center_y, ocr_label, [x, y, w, h]) in pixel coordinates.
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
    element_map = {}
    element_id = 1
    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = 0.4
    thickness = 1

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
        label_text = ocr_element_text(image_path, (bx, by, bw, bh))
        label_text = label_text.strip()[:20]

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
    from ..artifacts import preserve_capture

    prompt = f"Scan this annotated screenshot. Each green box has an ID number. Find the UI element that is currently selected or highlighted (it may have a checkmark, different color, or bold text next to it). What is the green ID number of that element? State only the number."
    raw = None
    detection = {
        "prompt": prompt,
        "target_element": target_description,
        "candidates": candidates,
        "response": None,
    }
    try:
        if llm.client and llm.model:
            raw = llm.send_message(prompt, [annotated_image_path], options)
            detection["response"] = raw
            preserve_capture(
                artifacts, item_id, phase, step,
                active=active_image, annotated=annotated_image_path,
                detection=detection,
            )
            if raw:
                match = re.search(r"\d+", raw)
                if match:
                    return int(match.group(0))
    except Exception as exc:
        detection["response"] = raw
        detection["error"] = f"vlm call failed: {exc}"
        preserve_capture(
            artifacts, item_id, phase, step,
            active=active_image, annotated=annotated_image_path,
            detection=detection,
        )
    return None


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
