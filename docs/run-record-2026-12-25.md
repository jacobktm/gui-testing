# Run record: 2026-12-25 — a witness that was wrong everywhere except at the ends, and the Sound page's first reading

Scope: `system76@10.17.90.120` (Pop!_OS 24.04, the box that gets driven) and
`system76@10.17.91.235` (Pop!_OS 26.04, read-only for the untouched-box comparison).
Nothing was run on the workstation: every number below was produced on a lab box, and every bundle named here
is on the box that produced it.  Deployed code on both boxes is proven by a matching `code_digest`.

This is the continuation of [2026-12-24](run-record-2026-12-24.md), which ended with the drag verb proven and
the Panel page's sliders as the next thing to drive.

## The ratio was wrong everywhere except at the two ends

`harness/gui/slider.py`'s `read_track` reports where a slider's disc sits as a ratio along the track, and it
computed that as `(handle.x - groove.x) / groove.width`.  The groove mask is the **thin grey line**, and the
filled part of a slider is accent-coloured, not grey - so at any mid-range value `groove` is only the stretch
*to the right of the handle*.  Measured on 10.17.90.120 on a row whose own number was `45`:

```
fill   [1153, 713, 119, 24]      groove [1272, 713, 123, 24]      handle x 1261
old: (1261 - 1272) / 123 = -0.09  -> clamped -> ratio 0.0
new: track = fill + groove = [1153 .. 1395]; (1261 - 1153) / 242 = 0.446
```

and the row that reported `0.0` at `45` reported **`0.517` at `52`** once the track was measured as fill +
groove - which is the number the row prints, read off the pixels.  The formula's shape is the worst possible failure for a witness.  On the untouched 26.04 box, whose row drew
`100` (probe bundle `/tmp/opencode/panel-opacity-runs/20261225T004409Z-7359e1`: `fill [3606,707,253,25]`,
`groove [3281,707,11,25]`, `handle x 3848`), the old arithmetic was `(3848 - 3281) / 11 = 51.5`, clamped to
**1.0**, and the corrected track gives `(3848 - 3281) / 578 = 0.981` - both "right" at the end of the range,
one of them by accident.  **Correct at both extremes, wrong in between**, so every read that landed on an end
looked fine.

The consequence that matters more than the arithmetic: a product fault had been written down against that
number - `size=S` with the disc at ratio **0.751**, "the row draws its value in the wrong place".  Re-measured
on a clean install the test passed, and the 0.751 came from a divisor that was not the track, so the claim is
withdrawn here rather than left in a docstring: `test_the_panel_size_row_draws_its_handle_where_its_value_is`
now says what it asserts, and says the original number was an artifact.  The assertion stays, because the
reason it is worth having never depended on that measurement - clicking the track resizes the panel to *the
click*, so a row that puts its value in the wrong place resizes the panel the wrong way.

## Aiming at a value: one press, where the range says the value belongs

`set_slider_value` had been restoring the opacity row with proportional drags, and the restore ping-ponged
`46 -> 4 -> 46 -> 4` for all six steps.  The cause is the control's own behaviour, now measured twice:
**a button-down on this slider jumps the value to where it lands.**  A run that aimed a press at what the
handle pick called the groove's middle took a row sitting at `4` to about `50` before its drag had started.
Once that is known, aiming is not a control loop at all:

```
[cosmic] slider 'Opacity' at the target 100 with one press at [1395, 725]
  store diff: {'appeared': [], 'changed': ['com.system76.CosmicPanel.Panel/v1/opacity'], 'gone': []}
```

That press came from `track = [1153, 713, 242, 24]` and the range the row prints (`0`..`100`): press at
`left + fraction * width`.  The drags remain as the fallback tier when the press does not land or the value
cannot be read back, and the proportional gain now halves on overshoot and stops when the value cycles instead
of converging.  That is also how 10.17.90.120 got its panel back: the earlier version of the test had left the
panel's background at `0`, fully transparent, and it now reads `100` again with the store key back at the
default.

The row's store key is worth repeating because it is the second one found this way (after `show_seconds`):
`com.system76.CosmicPanel.Panel/v1/opacity`, **absent on an untouched install** - the untouched 26.04 box drew
`100` with no such file anywhere under `~/.config/cosmic` or `~/.local/state/cosmic` - and the store holds a
**fraction** (`0.46`) while the row prints a percent (`46`).  An assertion that compares the two has to know
that before it compares them.

## The three Panel-page tests, re-measured with the corrected track

Run `20261225T012420Z-50696b` on 10.17.90.120 (bundle `~/gui-testing/artifacts/20261225T012420Z-50696b`,
log `~/logs/sliders.log`; its manifest records all three tests `passed` and `pytest_not_run: []`):
**3 passed in 305 s**, nothing skipped.  What makes this run worth recording is not the count, it is that two
independent readings now agree:

| row | the number the row prints | how it was read | `ratio` from the pixels |
| --- | --- | --- | --- |
| opacity, before | `100` | model (OCR read `['opacity']`, no digits) | **0.982** |
| opacity, after a 120 px drag left | `50` | OCR | **0.496** |
| size at `XS` | - | the store says `XS` | 0.103, against a band of 0.00-0.18 |

The store agreed with both: `com.system76.CosmicPanel.Panel/v1/opacity` went `'1.0' -> '0.5'` while the row went
`100 -> 50`, and the only key touched in either root was that one.  Before the fix the same two moments read
`ratio 0.0` and `ratio 0.0` - a witness that had been reporting "the handle is at the left end" for a handle
sitting in the middle.

The size test also restored itself, which the earlier version did not do: the drag took `size` from `XS` to `L`
(the strip's text went 12 px tall at y 16-30 to 17 px at y 18-56, frame changed 40 785 px) and the run ended with
`size` back to `'XS'`.

One honest wrinkle in the size row's pixels: at `XS` its handle reads
`{'x': 1176, 'width': 6, 'height': 5, 'how': 'fill-end (no thickness spike: the groove may be all handle, or too thin)'}`
- that row is a four-stop control, so there is no disc to find a thickness spike on, and the fallback (the end of
the accent fill) is what the ratio is measured from.  It is a weaker read than the opacity row's disc, and it is
reported in the record rather than smoothed over.

## Two definitions of one idea, and the deploy proof that could not match a bundle

`scripts/deploy.sh` prints "code matches" by hashing the tree here and there.  A run bundle records its own
`code_digest` too, and those two numbers had never once agreed: the sliders run above records
`144 ee31d744f2f402e1` while the deploy that produced that tree printed `144 45196523f67d5448`.  Same file
count, same contents, different value - because **the two implementations hashed in different orders**:
`conftest._code_digest()` walked `harness handlers workflows scripts probes`, then the loose files, then
appended `tests` **last**, while `deploy.sh` walked its own list with `tests` sixth of eleven.  Order is part of a
hash, so the two numbers could never match.

That is not a harmless cosmetic, and it is the opposite of harmless in the *pessimistic* direction: the comment
over the deploy code said "the number this prints is the number the run will record", so anyone cross-checking a
bundle against a deploy line would have concluded the box had run something else and thrown away good results.
The deploy itself was sound - its two sides were computed identically - but the guarantee everyone believed it
provided was not the guarantee it delivered.

`harness/artifacts/code_digest.py` is now the single definition: the file set, the suffix set (`.py` **and**
`.sh`, because a rewritten `scripts/` file once slipped through a `*.py` digest), the traversal order, and the
`"N digest16"` line.  `conftest._code_digest()` calls it, and `deploy.sh` calls it on both sides, so there is no
pair of implementations left to drift.  Two consequences to keep in mind:

* digests recorded **before** this change are not comparable with digests recorded after it: the file set grew
  (this module itself is now covered) and the order changed.  A run's bundle and a deploy line only mean
  something to each other when both come from the same side of 2026-12-25;
* `tests/` is in the list because a changed assertion changes a verdict as much as changed code - that was
  already true of the conftest copy, and the module keeps it, in a fixed position, with a comment saying the
  position is load-bearing.

## The Sound page, read before any of it was written

`probes/sound_rows.py`, probe run `20261225T012201Z-da3269`, changed nothing beyond the page tracker the
settings app writes when it navigates.  The page's words, with their coordinates:

| row | words, in x order | y |
| --- | --- | --- |
| section heading | `Sound` (OCRed as `20und`, conf 52.5) | 206 |
| section heading | `Output` x 782 | 257 |
| **`Output volume` slider** | `Output` x 806, `volume` x 855, `40` x 1150 (conf 95.2) | 298 |
| device row, opens a list | `Output device` … `Speakers` `PCH`, `>` at `[1397, 351]` | 348 |
| **`Balance` slider** | `Balance` x 806, `Left` x 1148, `Right` x 1381; no number | 397 |
| switch row | `Amplification` x 805, description `Allows the volume to raising to 150%` | 440 |
| section heading | `Input` x 782 | 513 |
| **`Input volume` slider** | `Input` x 806, `volume` x 843, `100` x 1147 (conf 96.7) | 555 |
| device row, opens a list | `Input device` … `Internal Microphone` `HDA Intel PCH`, `>` at `[1397, 608]` | 604 |
| switch row | `Amplification` x 805 | 648 |
| sub-page | `Applications` x 805 | 734 |
| sub-page | `Device profiles` x 806 | 806 |

Three things this settled that no test could have settled afterwards:

* **the two sliders share the word `volume`** (x 855 on the output row, x 843 on the input row), and the word
  `Output` appears three times - the heading, the slider row, the device row.  `_slider_band` used to pick the
  leftmost word that matched the label, which for `Output volume` is the **heading**, and for `Volume` alone is
  the **input** row.  A multi-word label is now required to be read as a phrase, and a phrase that cannot be
  read on one line returns "not found" with the tokens' positions, instead of quietly aiming at a heading.
* **the `Balance` row prints no number** - its ends are the words `Left` and `Right`, and the model said so
  (`ANSWER: NONE`, "only the text 'Left'"), so that item's witness has to be audio, not the row's pixels.
* **there is no `Mute` word on this page**, so the checklist's app-volume mute control is icon-only and belongs
  to the set-of-mark path like the pencil on the About page.

## The witness the checklist predicted does not carry two of its items

The checklist's Sound table predicted `wpctl`.  `wpctl` is there and answers one number per device
(`Volume: 0.40` on the sink, `1.00` on the source), but `wpctl inspect` on this box answers
`audio.channels = "2"` and nothing else channel-shaped - no per-channel volume, no balance, no mute flag.
`pactl`, on the same box, answers all three:

```
Sink #61
    Name: alsa_output.pci-0000_80_1f.3.analog-stereo
    Mute: no
    Volume: front-left: 26214 /  40% / -23.88 dB,   front-right: 26214 /  40% / -23.88 dB
    Balance: 0.00
    Base Volume: 65536 / 100% / 0.00 dB
```

So the **balance** item is witnessed by the two channel numbers, the **mute** half by `Mute:`, and the
**amplification** item by `Base Volume` and the dB column - and the volume rows' percents are the same number
as the row's printed percent, which makes "aim the row, read the sound server" the strongest available
assertion.  Two adjustments that came out of reading the code rather than running it:

* `run_witness`'s `answer` field is a **display** field - whitespace-collapsed and cut at 200 characters - so a
  `pactl list sinks` block on a box with two sinks is truncated and its newlines are gone.  Anything that
  parses a witness has to read `stdout`.
* **this box has two sinks** (`hdmi-stereo` and `analog-stereo`, both at 40%), so the comparison is made
  against the sink named by `pactl get-default-sink`, resolved to its own block, rather than against whichever
  device an alias happened to resolve to.

`probes/sound_rows.py --toggle WORD` is the second half of the reading: it clicks a switch row's label and then
the content area's right edge on that line, and reports which of the two the sound server and the store say
acted - COSMIC right-aligns a switch, and the label may be a plain label.  `Amplification` is the row it is
written for, and its state had **not** been measured when the volume tests were, which is why those tests treat
a row reading above `100` as "the scale is wrong for this box" and skip rather than aim.

## The attribute checker's first run: one crash and nineteen false positives

`scripts/check_attrs.py` had never run anywhere when it ran on 10.17.90.120, and its first output was a
traceback - `ast.comprehension` carries no `lineno`, so recording a comprehension target crashed the script.
Its second output was 19 findings and **not one of them was real**:

* `_flavors.append`, `_flavors.sort` - `_flavors` is `list[type["PlatformFlavor"]]`, and a container's
  attributes are the collection's; the checker was judging the list as if it were an element.  Same shape for
  `crops.active`, where `crops` is a `list[DisplayCrop]`.
* `wf.detect_graphics_mode`, `wf.get_brightness`, `wf.validate_profile` - defined on a **base class**
  (`System76PowerGUIWorkflow`), which Python resolves and the checker did not know about.

Both rules are now in the checker, and the lesson is written where the checker can be judged by it: a preflight
check that generates false positives gets deleted, so the two rules that suppress noise are load-bearing, not
polish.  It has produced **zero** true findings so far, against three real attribute typos that reached lab
boxes on 2026-12-24 (`artifacts.record_test`, `artifacts.directory`, `word.confidence`) - all three of which it
would now catch, since two of them were reads off names bound to a repo class in the same file.
