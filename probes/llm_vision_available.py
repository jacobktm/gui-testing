#!/usr/bin/env python3
"""Does the configured multimodal model actually receive pixels?  The precondition for every SoM item.

Nothing in the checklist can be located by a vision model until this is true on the box that runs it, and the
answer is not in the config: `harness/llm_client/strata_client.py` base64-encodes PNG paths into OpenAI
`image_url` parts, and a llama.cpp server only sees them if it was started with a multimodal GGUF and its
mmproj loaded.  A server without mmproj usually answers anyway - it just never saw the image - which is the
failure mode this probe exists to catch, because it looks like a bad model answer rather than a missing
capability.

The test is deliberately two synthetic images with one right answer each, so a correct reply can only come
from the pixels.  Real screenshots are not used: their content is not known to the probe, so a wrong answer
could not be attributed.

    image 1: solid red 64x64      image 2: solid green 64x64
    question: "Two images are attached. For each, say red or green."

Printed, in order: the provider and model the harness resolves to, whether `send_message` accepted the image
list, the raw reply, and the verdict as colours seen vs colours expected.  Nothing is asserted: this is setup
and capability measurement, and `docs/checklist-coverage.md` records the answer for the box that ran it.

Run on the box, in the session environment:

    .venv/bin/python probes/llm_vision_available.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from harness.llm_client import get_llm_client  # noqa: E402

SCRATCH = Path("/tmp/llm-vision-probe")
SCRATCH.mkdir(parents=True, exist_ok=True)

PROMPT = ("Two images are attached, in the order given. For each image, answer with one word: red or green. "
          "Format exactly: image1=<colour>, image2=<colour>. Return ONLY that.")


def swatch(name: str, bgr) -> Path:
    """One flat colour, so the only possible source of the answer is the pixel data."""
    image = np.zeros((64, 64, 3), np.uint8)
    image[:, :] = bgr
    path = SCRATCH / name
    cv2.imwrite(str(path), image)
    return path


def main() -> int:
    images = [swatch("image1_red.png", (0, 0, 255)), swatch("image2_green.png", (0, 200, 0))]

    llm = get_llm_client()
    print(f"provider={llm.provider_name} model={llm.model!r} connected={bool(llm.client)}", flush=True)
    if not llm.client:
        print("VERDICT: no LLM endpoint - the harness could not connect, so no SoM item can run")
        return 1

    raw = None
    error = None
    try:
        raw = llm.send_message(PROMPT, [str(path) for path in images])
    except Exception as exc:  # noqa: BLE001 - the exception *is* the measurement
        error = f"{type(exc).__name__}: {exc}"
    print(f"reply: {raw!r}", flush=True)
    if error:
        print(f"error: {error}", flush=True)

    text = (raw or "").lower()
    saw = {"image1": [c for c in ("red", "green") if c in text.split("image1")[-1][:20]],
           "image2": [c for c in ("red", "green") if c in text.split("image2")[-1][:20]] if "image2" in text else []}
    expected = {"image1": "red", "image2": "green"}
    correct = all(expected[key] in saw[key] for key in expected)
    print(f"colours seen: {saw} | expected: {expected}", flush=True)
    if correct:
        print("VERDICT: pixels reach the model - SoM location is usable on this box")
        return 0
    print("VERDICT: the model did not report the two colours correctly, so it cannot be trusted to locate "
          "anything on a screenshot from this box (endpoint up, vision not proven)")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
