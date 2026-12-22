#!/usr/bin/env python3
"""Capture the About page's Device name row at every state, as images, and print the geometry.

The pencil probe found two points along the row that repaint (~1000 px at `content right edge - 88` and
`value + 40` px) without leaving the page - consistent with an icon that highlights on hover - but a
1500 px threshold rejected them and typing afterwards never reached `hostnamectl`.  Numbers cannot tell
me what the row looks like; the captured crop can, so this probe saves the row band (and the whole
window) at five states and leaves them on the box for inspection:

    before, after clicking each of the two hot points, after typing, after Tab, after Enter

The hostname is restored whatever the probe finds.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.cosmic.rows import content_box  # noqa: E402
from harness.cosmic.state import run_witness  # noqa: E402
from harness.dotool import key, key_down, key_up, type_text  # noqa: E402
from harness.gui.framediff import changed  # noqa: E402
from harness.gui.ocr import find_phrase, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

import cv2  # noqa: E402


def save_frame(image, path: Path) -> None:
    """Write one crop out, so the row can be looked at rather than described."""
    cv2.imwrite(str(path), image)

STATIC = "hostnamectl --static"
OUT = Path("/tmp/rows")
OUT.mkdir(exist_ok=True)
wf = CosmicSettingsWorkflow(artifacts=None)
print("OPEN", wf.open_settings(item_id="pencil3").success, flush=True)
wf.go_to_page("system", item_id="pencil3")
about = wf.open_subpage("About", item_id="pencil3")
print("ABOUT %s" % about.summary, flush=True)
original = run_witness(STATIC)["answer"]
candidate = original + "-gt"


def row_state(tag: str, note: str = "") -> None:
    frame, _ = wf._shoot(None, "pencil3", tag)
    box = content_box(wf.window)
    words = words_in_region(frame, box)
    line = find_phrase(words, "name", region=box)
    where = ""
    if line:
        # find_phrase returns the matched word separately from the words to its right,
        # and a one-word match has an empty "line".
        row = [line[0]["first"]] + line[0]["line"]
        label = min(row, key=lambda w: w.box[0])
        band = [label.box[0], label.box[1] - 14, box[0] + box[2] - label.box[0], 40]
        save_frame(frame[band[1]:band[1] + band[3], band[0]:band[0] + band[2]],
                   OUT / f"{tag}-row.png")
        window = wf.window
        save_frame(frame[window[1]:window[1] + window[3], window[0]:window[0] + window[2]],
                   OUT / f"{tag}-window.png")
        where = "row=%s band=%s words=%s" % ([w.word for w in row], band,
                                             " ".join(w.word for w in row))
    print("STATE %-18s %-40s hostname=%r %s" % (tag, note, run_witness(STATIC)["answer"], where),
          flush=True)


row_state("0-before")
box = content_box(wf.window)
right = box[0] + box[2]
frame, _ = wf._shoot(None, "pencil3", "measure")
words = words_in_region(frame, box)
line = find_phrase(words, "name", region=box)
row = [line[0]["first"]] + line[0]["line"]
label = min(row, key=lambda w: w.box[0])
value = max(row, key=lambda w: w.box[0] + w.box[2])
y = label.box[1] + label.box[3] // 2
print("ROW y=%d label=%s value=%s right=%d" % (y, label.box, value.box, right), flush=True)

for tag, x in (("hot-right-88", right - 88), ("hot-value+40", value.box[0] + value.box[2] + 40)):
    before, _ = wf._shoot(None, "pencil3", tag + "-before")
    wf._click_frame(int(x), y, note=f"hot point {tag}", item_id="pencil3")
    time.sleep(1.5)
    after, _ = wf._shoot(None, "pencil3", tag + "-after")
    b = [label.box[0], label.box[1] - 14, right - label.box[0], 40]
    crop_a = before[b[1]:b[1] + b[3], b[0]:b[0] + b[2]]
    crop_b = after[b[1]:b[1] + b[3], b[0]:b[0] + b[2]]
    save_frame(crop_b, OUT / f"{tag}-crop.png")
    print("HOT %-14s x=%d row_px=%d" % (tag, x, changed(crop_a, crop_b)[0]), flush=True)
    key("escape")
    time.sleep(1.0)

# type through the more promising point, and capture each commit attempt
wf._click_frame(int(right - 88), y, note="edit affordance for the typing test", item_id="pencil3")
time.sleep(1.2)
type_text(candidate, delay=0.09)
time.sleep(1.2)
row_state("1-typed", "after typing the candidate name")
key("tab")
time.sleep(2.0)
row_state("2-tab", "after Tab")
key("return")
time.sleep(3.0)
row_state("3-enter", "after Enter")

if run_witness(STATIC)["answer"] != original:
    wf._click_frame(int(right - 88), y, note="pencil for the restore", item_id="pencil3")
    time.sleep(1.0)
    key_down("leftctrl"); key("a"); key_up("leftctrl")
    time.sleep(0.4)
    type_text(original, delay=0.09)
    key("return")
    time.sleep(3.0)
print("HOSTNAME now=%r (original %r)" % (run_witness(STATIC)["answer"], original), flush=True)
print("CLOSE", wf.close_settings(item_id="pencil3").success, flush=True)
print("IMAGES %s" % " ".join(sorted(p.name for p in OUT.glob("*.png"))), flush=True)
