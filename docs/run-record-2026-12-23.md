# Run record: 2026-12-23 — the multimodal locator became the locator, and three of my own measurements were wrong

Scope: the COSMIC boxes only — `system76@10.17.90.120` (24.04) and `system76@10.17.91.235` (26.04).
Nothing was run on the workstation; every number below was produced on a lab box and every bundle named here
is on the box that produced it.

## Why this work happened

Checklist item 36 was passing on the wrong thing.  It reached the hostname entry by aiming at **ink runs** —
columns in the row band that differ from that band's own background colour — which is a workaround for the fact
that OCR cannot name an icon.  Locating an unnamed affordance is exactly what the screenshot + OpenCV
set-of-mark + multimodal model + `dotool` stack exists for, so the ink scan was moved from being the method to
being a fallback behind the model, and the model path was built and measured instead of assumed.

## First the precondition: do pixels reach the configured model?

`config.json` on both boxes selects provider `strata`, host `10.17.89.90:8002`, model
`qwen3.6-35b-a3b-ud-q4_k_xl`.  A llama.cpp server with no `mmproj` loaded answers anyway, so "the client
connected" proves nothing.  `probes/llm_vision_available.py` asks about two synthetic swatches instead, where
the only possible source of the answer is the pixels:

```
provider=Strata model='qwen3.6-35b-a3b-ud-q4_k_xl' connected=True
reply: 'image1=red, image2=green'
VERDICT: pixels reach the model - SoM location is usable on this box
```

Identical on both boxes.  Every SoM item below is downstream of that line.

## What landed

* **`harness/gui/locate.py`** — the loop: OCR names the row, OpenCV segments the shapes in the band, each is
  marked with a colour+shape id, the model picks one, the caller's effect check decides whether the loop stops,
  and a failed aim is excluded and re-asked.  Empty candidate set → the model is asked for the **text next to**
  the control and OCR looks for that, and the region is widened for the next round.
* **`mark_style="color"` in `generate_set_of_mark`** — colour+shape ids, the form the side project's sweep
  measured at 4/5 by effect against 1/5 for digits.
* **`ask_about_sheet` / `answer_segment` / `parse_mark_answer` / `parse_number_answer`** — one place that puts a
  sheet in front of a model and archives the prompt, the crop, the sheet and the raw reply; and a parser that
  reads the *answer* part of a reply, against the ids actually offered.
* **`probes/som_affordance_loop.py`** — the same question `edit_row` asks, against the real About-page row, with
  every aim's effect measured and the ink runs printed as an independent cross-check.
* **Artifact economy** — `evidence=True` marks the frames a verdict rests on; everything else stays in scratch
  and is flushed into the bundle when a test fails or skips.  `GUI_TESTING_DEBUG_ARTIFACTS=1` (or
  `"artifacts": {"debug": true}`) keeps all of it.  See the 54-file finding below.
* **`harness.dotool.normalize_key`** — key names are checked against a measured table, see the Escape finding.

## Five probe runs, each one teaching one defect

| run (26.04 unless noted) | what it showed |
| --- | --- |
| `20261223T170356Z-f55d7c` | Three candidates (`red`, `green`, `blue`).  The model answered **`green rectangle`** and the green box *was* the pencil — my strict shape-synonym rule discarded a correct pick, because the ids offered had no shape in them.  The loop fell back to geometry. |
| `20261223T170839Z-575caa` | The model reasoned correctly — *"a **green** square button containing a white icon … consistent with a stylized pencil"* — and concluded `green pencil`.  Its reasoning also mentioned "the red box", so a substring search over the whole reply called it `ambiguous reply, matched ['green','red']`.  Same correct answer, second way to lose it.  This run also printed `dotool: WARNING: impossible key for layout: escape`. |
| `20261223T172003Z-0db875` | With the `PICK:` protocol: `PICK: Green Pencil` → aim `[3837, 296]` → the row band changed **1182 px**, page guard intact.  Both rounds picked the same box. |
| 24.04, same probe | The 12 px-tall search band segmented **nothing** — an ink-14 px pencil cannot fit in a band built from a 7 px OCR word box.  After one widening: 2 candidates, `PICK: GREEN` → `[3303, 334]`, **0 px** from the measured pencil ink at x=3297-3309, band changed 1084 px. |
| 26.04, same probe, after the fix | 7 candidates, `PICK: cyan` → `[3837, 297]` = the pencil. |

## Three claims of mine that this corrected

1. **"The pencil is at x=3624 on 26.04."**  Wrong, and the annotated sheet shows it: x=3619-3666 is the row's
   **value text** `pop-os`; the pencil is the box at **x=3829-3846 (centre 3837)**.  The ink-run method had
   called the text an icon — which is what "not background" is good at.  On 24.04 the two are the other way
   round (value text at x=3085-3132, pencil at x=3295-3312), which is why the 24.04 figure happened to be
   right.  `probes/som_affordance_loop.py` now carries the corrected pair, and `docs/run-record-2026-12-22.md`'s
   "pencil's ink spans x 3165-3220, centred at 3192" describes the 24.04 row, where that is the pencil.
2. **"Escape is sent before the next candidate."**  It was not.  `key("escape")` is a silent no-op: dotool
   refuses `escape` (`key esc` is the name that exists), and in `dotoold` pipe mode the refusal goes to the
   daemon's stderr where the harness cannot see it.  Every older `edit_row` attempt list therefore describes a
   row that stayed in whatever state the previous aim left it in — visible in the first two probe runs, where
   aims at 3624/3641/3654 changed 1182/978/**0** px, and after the fix all four aims of the same transition
   change the same 1182 px.
3. **A mark's shape word is not always about a shape.**  The side project's rule (reject `blue rectangle`
   rather than guess the `blue` dot) only applies when another offered id carries that shape.  When the colour
   is unique among the ids, the word describes the drawn box, and rejecting it throws away the right answer.

## Item 36 through the model-located affordance

Both boxes, `pytest tests/cosmic-settings/test_system_hostname.py`:

| box | run | result | what the locator did |
| --- | --- | --- | --- |
| 24.04 | `20261223T173230Z-daa4a7` | **3 passed in 311 s** | 7 candidates; `PICK: orange` → `[3304, 335]`; `focused_from: model`, **1 model call**; `hostnamectl --static` `pop-os → pop-os-gt` |
| 26.04 | `20261223T173920Z-927855` | **3 passed in 225 s** | 7 candidates; `PICK: cyan` → `[3837, 297]`; `focused_from: model`, **1 model call**; `hostnamectl --static` `pop-os → pop-os-gt` |

So the pencil is now found by the multimodal path on both releases, in one call each, and the ink-run scan is
only ever reached when the model refuses or the endpoint is down.  Each run's bundle holds the marked sheet,
the prompt, the raw reply and the aim's effect.

## Artifact economy, measured before and after

One panel auto-hide item had archived **54 files**, nearly all of them crops of the same top strip taken at
different moments.  Frames are now evidence by declaration (`_shoot(..., evidence=True)`, and the auto-hide
flip passes it for exactly the strip pair its claim is measured from); working frames stay in scratch, capped
at 10 per item, and `flush_working` moves them into the bundle only for a `failed` or `skipped` outcome.  The
24.04 hostname item above archived **11 entries** for the main test and 4 each for the restore and no-op tests,
and the `edit-row-failed` path still saves everything when the locator cannot reach an entry.

## Full suite on both boxes, after all of the above

`pytest tests/cosmic-settings -q`, one box at a time (they share the one vision endpoint):

| box | run | result | what each outcome is |
| --- | --- | --- | --- |
| 10.17.90.120 (24.04) | `20261223T174628Z-3476fa` | **1 failed, 15 passed, 1 skipped in 17:05** | failed = `test_the_top_panel_clock_follows_the_toggle`, the kept item-32 red; skipped = item 33's seconds gap |
| 10.17.91.235 (26.04) | `20261223T180402Z-196d4a` | **1 failed, 13 passed, 3 skipped in 17:11** | same single failure, with the same three timed readings (`11:16AM`, `11:17AM`, `11:17AM` at 2 s, 20 s and 45 s); skipped = item 33 plus item 7's two mode halves, whose precondition gap on 26.04 is unchanged (`clicking 'Dark' reported 'Dark'`, `CosmicTheme.Mode/v1/is_dark` still unset) |

So the artifact change did not move a single verdict: the four panel/dock auto-hide items, the power item, the
session items and all three hostname items are green on both releases, and the only red is the one kept on
purpose.  The new scratch flush is visible in both logs - `flushed 32 working frame(s) into the bundle
(failed-call:failed)` for the failing clock test, which is exactly when those frames are wanted - while the
passing items archive their witnesses by name instead.
* `locate`'s anchor path (model tells OCR what to look for) has been exercised only when the segmentation came
  back empty; it has never yet been the thing that produced an aim.
* Still blocked for other reasons: the drag verb (items 15, 17, 19, 20, 31 and the Sound sliders), and the
  `Date & time applet` sub-page behind items 33-35.
