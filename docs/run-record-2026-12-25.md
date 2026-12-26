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

So the **balance** item is witnessed by the two channel numbers and the **mute** half by `Mute:`.  The
**amplification** half of that sentence was a prediction, and it has since been measured and withdrawn - see
"the amplification switch does not move the witness anyone predicted" below.  What survived is the strongest part:
the volume rows' percents are the same number as the row's printed percent, which makes "aim the row, read the
sound server" the strongest available assertion.  Two adjustments that came out of reading the code rather than
running it:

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

## The attribute checker's first two runs: one crash and nineteen false positives, then nine

`scripts/check_attrs.py` had never run anywhere when it ran on 10.17.90.120, and its first output was a
traceback - `ast.comprehension` carries no `lineno`, so recording a comprehension target crashed the script.
Its second output was 19 findings and **not one of them was real**:

* `_flavors.append`, `_flavors.sort` - `_flavors` is `list[type["PlatformFlavor"]]`, and a container's
  attributes are the collection's; the checker was judging the list as if it were an element.  Same shape for
  `crops.active`, where `crops` is a `list[DisplayCrop]`.
* `wf.detect_graphics_mode`, `wf.get_brightness`, `wf.validate_profile` - defined on a **base class**
  (`System76PowerGUIWorkflow`), which Python resolves and the checker did not know about.

Two rules later the same command reported **9**, and reading those nine found two more noise classes, both now
closed: `f.__name__` over a list of classes (every object answers its dunders - that attribute is not the class's
to define), and `crops.append` where `crops` is a `list[DisplayCrop]` in one function and a `DisplayCrops` in
another (the checker is per-module, has no scopes, and a name bound to two classes has no answer to give).

So the honest sentence is this: **as of today the checker has found nothing.**  Its output on the whole tree is
empty.  It exists for three attribute typos that did reach lab boxes on 2026-12-24 - `artifacts.record_test`,
`artifacts.directory`, `word.confidence` - all three of them reads off a name bound to a repo class in the same
file, which is the shape it does check, and it is wired into the preflight as printed output rather than as a
gate because a guard that has not yet caught anything is insurance, not a result.  What today did establish is
the shape of the work: four of the five rules in that file exist because a run on a real tree produced a finding
that was wrong, and a preflight check that cries wolf gets ignored, which is worse than not having it.

## The Sound volume tests' first run: three failures, and every one of them was mine

Run `20261225T012936Z-4e87c3` on 10.17.90.120 (`[code] 145 files, digest 1875910a36c368aa`, log
`~/logs/sound-vol.log`): **3 failed, 1 passed in 1260.93 s**.  Nothing in it is a product fault.  All three
failure messages describe my own code, and each one was a *witness* problem rather than a control problem, which
is the category that matters here: a wrong witness can invent a product fault, and one of these three nearly did.

**1. A regex read `Base Volume:` as a third audio channel.** The parser looked for `name: raw / NN%` anywhere in
the sink's block, and `Base Volume: 65536 / 100% / 0.00 dB` answers that pattern.  So the sink that was really at
40% read:

```
{'front-left': 40, 'front-right': 40, 'volume': 100}     mean -> 60%
```

and the test failed as *"the 'Output volume' row reads 40 while the sink is at 60%"* - a claim that the page lies
about the device it is showing, produced entirely by my parse.  Channels are now taken from the `Volume:` line
only, per line, and `Base Volume:` and `Balance:` have their own fields.

**2. A 3 px grey speck became the left end of a slider.** Yesterday's track fix unions the accent fill with the
grey groove, and the groove test was a **count** of line-thin columns rather than a **run**.  The input row has
40+ scattered line-thin grey columns whose longest consecutive run is 3 px, at x 818, and its fill starts at 1185:

```
groove [818, 547, 3, 24]   fill [1185, 547, 220, 24]   ->  "track" 587 px wide, for a 220 px control
```

Every press aimed by that span was in the wrong place - the aim for `80` was x 1287, which is 46% of the real
track and landed on 48 - and the proportional fallback then stopped at 39 after three steps.  Two rules fix it,
both written into `harness/gui/slider.py`: a groove has to be a **run** of at least `MIN_GROOVE_RUN` columns, and
the fill and the groove are only one track if they are **adjacent** (`TRACK_JOIN_GAP`); when they are not, the
span holding the handle is the track and `track_note` says what was rejected.  And because a span made of the fill
alone has the handle at its right end at *any* value - the same "right at the extremes, wrong in between" shape
as yesterday's divisor - such a span now yields **no ratio at all**, plus a `ratio_note` saying why, and
`track_complete: False`, which is what the press tier of `set_slider_value` refuses to aim at.

**3. The independence test compared against a baseline its own earlier half had moved.** It read both devices
once at the start, then asserted that aiming the input row left the sink where the test found it - and failed
with *"aiming 'Input volume' also moved the sink: 60% -> 50%"* when what had actually happened was that the
**output** iteration of the same test had driven the sink and its own restore had stopped short.  Each direction
now reads both devices immediately before its one press, so the interval being asserted about contains exactly
one actuation.

Three fixes, no product finding, and one number that survives from that run: `test_the_sound_page_shows_an_output
_and_an_input_volume_row` **passed**, with the row's printed percents and `pactl`'s per-channel percents agreeing.

## One reader of the sound server, one verb for a slider row

The parse above existed in a test file, and the amplification test needed it too.  It is now
**`harness/cosmic/audio.py`**: the device-name resolution, the block split, the per-channel/raw/percent/dB
reading, `Base Volume:`, `Balance:`, `Mute:`, the amplification switch's key, and the witness command list the
probe also uses.  Its docstring carries the four rules the parse has to keep right (resolve by name; read
`stdout`, never the 200-character `answer`; channels from the `Volume:` line only; `percent` is a mean and lies
about balance), so the next caller inherits the measurement instead of rediscovering it.

Alongside it, `CosmicSettingsWorkflow.slider_row(label, item_id=...)`: the row's band **and** the number it
prints, in one call.  Tests had been pairing `_slider_band` and `slider_value`, which is two chances to keep a
stale band.

## The amplification switch does not move the witness anyone predicted

`probes/sound_rows.py --toggle Amplification` answered the question the volume tests had had to skip around
(probe bundles `20261225T015054Z-38d937` and `20261225T015501Z-51c3b8`):

```
click at the label [815, 448] (reachable=True): 1 witness(es) moved,
  keys {'/home/system76/.config/cosmic': ['com.system76.CosmicAudio/v1/amplification_sink']}
VERDICT: the label acts
```

Three things came out of it, and one of them withdraws a claim this record made earlier today:

* **the label is the switch** - no need to find the switch's own pixels on this row;
* the switch's witness is **the store key** `com.system76.CosmicAudio/v1/amplification_sink`.  `Base Volume:`
  stayed at `65536 / 100% / 0.00 dB`, and both channel volumes stayed put, across the toggle.  **The checklist's
  predicted witness - base volume / dB above 0 - does not move**, so the sentence in this file that said
  amplification is witnessed by `Base Volume` has been corrected in place.  What the switch raises is the ceiling
  the row may reach, which is what the row's own caption says (`Allows raising the volume to 150%`);
* **the second click did not undo the first.** The probe clicked the same coordinates that had just worked and
  the key stayed `true` - which is how 10.17.90.120 came to be found with amplification on, and why
  `--no-restore` was added: a box already in the switched state needs **one** click, not two.  With that flag the
  box came back to `amplification_sink = false`.  A test restoring a switch must re-locate it first, which is
  what `act()` does on every call and what `tests/cosmic-settings/test_sound_amplification.py` relies on.

**Two rows on this page are labelled `Amplification`** - y 440 under the output section, y 648 under the input
one, both at the same x.  Picking by x is a coin toss, so the band locator now groups the matches by line, takes
the **topmost**, and records that it did (`"2 lines on this page carry 'Amplification' (440; 648); the topmost,
y 440, is used"`).  The verdict then confirms the choice from the state: the output row writes
`amplification_sink`, the input row `amplification_source`, and a test that sees the wrong key move reports a
**locator gap** rather than a product result.

`tests/cosmic-settings/test_sound_amplification.py` carries that design: one test asserts the switch flips its
key (with `Base Volume` printed unchanged, so the reader can see the non-witness), and one drives the output row
to the ceiling in **both** switch states with the same procedure - so a harness that cannot reach the far end
shows up as two equal ceilings and a skip, never as a product fault - and asserts what cannot be an aiming
artifact: if the page reads past 100, `pactl`'s highest channel has to be past 100 and the two numbers have to
agree.

## A malformed f-string reached a box, so the compile check moved where it cannot be skipped

A batch on 10.17.90.120 produced no evidence at all: `harness/gui/slider.py` had an f-string with a comprehension
split across two adjacent string literals, which is a `SyntaxError`, and it broke the **import** of
`harness.gui.slider` - so the probe died at import and pytest died loading `conftest.py`, after the box had been
armed and a Settings window had been opened.  `scripts/check_imports.py` catches exactly that error, but only for
a run started through `pytest.sh`, and long batches invoke `pytest` directly over ssh.  Being third-wheeling that
gate is the bug, so the check now has a place it cannot be skipped: `conftest.pytest_configure` compiles every
digest-covered `.py` in memory (`compile()`: no imports, no execution, no `.pyc`) and calls `pytest.exit` with the
`file:line: message` list.  `pytest.sh` gained the matching `bash -n` pass over every script it ships, which is
what makes the digest's `.sh` coverage mean something at start time too.

Both layers are limited in ways worth stating: the conftest gate cannot catch a broken **conftest.py**, because
pytest has to load that file to run the gate - that case stays with `pytest.sh` - and the compile pass must skip
`.sh` files, because reporting a shell script as a Python syntax error is how a gate gets switched off.

Today's static review, which is what those gates are for, found two more before they went anywhere: an `edit` that
joined two import lines into `code_digestfrom harness.reboot import (` (a SyntaxError of exactly the kind that had
just reached the box), and a test reading `result.report` from `act()` when `WorkflowResult`'s fourth field is
`data` - an `AttributeError` at the first click, and a shape `check_attrs.py` cannot see, because `result` is
bound to a call rather than to a class named in the file.  That limitation is now written in the checker.

## Four passed in 151 seconds, and the two WARNINGs it printed were also mine

The Sound volume tests, re-run with the parse and track fixes (bundle `~/gui-testing/artifacts/20261225T015558Z-2e86c5`,
log `~/logs/sound-vol3.log`, **`4 passed` in 151.83 s**).  Compare that with the 1260.93 s of the failing run
(`20261225T012936Z-4e87c3`): the press tier aims once, where the drag cascade needed a read and a drag per step,
and the whole four-test module went from twenty-one minutes to two and a half.  The numbers that make the pass
worth believing are the two readings agreeing in the same breath:

```
'Input volume'  at the target 45 with one press at [1279, 559]   row 70 -> 45   source 70% -> {front-left: 45, front-right: 45}
'Output volume' aimed at 31: its own sink 51% -> 31%, the other source 70% -> 70%
'Input volume'  aimed at 50: its own source 70% -> 50%, the other sink 31% -> 31%
```

and the corrected track arithmetic is what made those presses land: fill `[1185,547,105,24]` + groove
`[1283,547,112,24]` → track 217 px, handle x 1279 → **ratio 0.448** on a row reading `45`.

Two `WARNING:` lines in that passing run were misleading, and both were mine.  They read

```
WARNING: 'Output volume' was left away from its starting value (31% vs 51%); restore reached=True value=51
```

which is self-contradictory, and the contradiction is the tell: the message quoted the reading taken **before**
the restore press and never re-read after it.  Under it sits a second, real observation - the same pair of numbers
appears for both rows, which is what a `pactl` read taken immediately after a press returns when the page has
already drawn the new value and the server has not reported it yet.  So:

* the restore now re-reads and warns only if the device is actually still wrong, printing the settled value when
  it is right;
* `harness/cosmic/audio.py: settled_state(which, want)` reads the device until it agrees or a bounded timeout
  expires, recording `attempts` and `settled`.  A witness that answers late is not evidence that a control did
  nothing, and it is certainly not evidence that two rows are wired together - which is why the independence test
  now settles the device it just aimed at and **only then** reads the other one, the order that gives a real
  cross-device effect its best chance to show up.

## Arming a fresh box was blocked by the wrong interpreter, and by sudo-rs

`pytest.sh --setup-only` had never worked on either rebuilt COSMIC box: `/usr/local/libexec/gui-testing-privileged`
and `/etc/sudoers.d/gui-testing` were simply absent, so the system76-power CLI suite could not arm sudo and its
reboot-aware half was unreachable.  Two separate causes, found in order on 10.17.91.235 (26.04):

**1. The requirements preflight asked the wrong interpreter.** It ran `python3 scripts/check_setup.py`, i.e.
`/usr/bin/python3`, and that module probes whether `cv2` and `numpy` are *importable*.  The box's own `.venv` has
`cv2 5.1.0` and `numpy 2.5.5` - the same interpreter every test then runs under - while the system python has
neither.  So the preflight reported `opencv: python module cv2 not importable in /usr/bin/python3`, and because a
missing **tool** is fatal, `pytest.sh` refused to start **before it could reach the privileged section**.  Every
fresh box was unarmable because of one word on one line.  The call now uses `$VENV_DIR/bin/python3`: the
interpreter a requirement has to be satisfied in.

**2. sudo-rs keys its credential to the process, not the terminal.** With the first cause fixed, the run reached
the helper install and died with `sudo: A terminal is required to authenticate`.  Measured side by side on that
box (`sudo-rs 0.2.13-0ubuntu1.3`): after `sudo -S -v` in a shell, `sudo -n true` succeeded **in that shell**, in a
`bash -c` child of it, and 45 seconds later - but **failed inside a script file** run from it.  Classic sudo keys
its timestamp by tty, which is why priming over an ssh connection has always worked here; sudo-rs keys it by
process, so priming the shell you ssh into does nothing for `pytest.sh`, which authenticates as its own process.
The fix is explicit rather than clever: `GUI_TESTING_SUDO_STDIN=1` makes `run_as_root` read the passphrase from
stdin **once, in the process that will use it**, and every later `sudo -n` in that process reuses it.  It is
opt-in because this script's stdin is usually a here-doc of commands, and reading a "passphrase" out of that would
hand a command line to sudo.

With both fixed, the command that had never once worked finished (`rc=0`) and left the box armed:

```
-rwxr-xr-x root root  384  /usr/local/libexec/gui-testing-privileged
-r--r----- root root  661  /etc/sudoers.d/gui-testing
$ sudo -n /usr/local/libexec/gui-testing-privileged status
{ "desktop": "cosmic", "display_manager": "cosmic-greeter", "autologin_backup": "/var/lib/gui-testing/autologin.json",
  "passwordless_sudo": true, "boot_recovery_hold": "/var/lib/gui-testing/keep-setup" }
```

That box also carries `system76-power 1.2.8~1797592678~26.04~03dd74e` at `/usr/bin/system76-power`, so the
system76-power suite can run there.  One asymmetry to notice **before** writing the power-mode item's second
witness: `powerprofilesctl` is not on that box, and no code in this harness reads `net.hadess.PowerProfiles` at
all yet - the `ActiveProfile` witness appears only in the requirement text and the checklist.  So it is not a
missing package today; it is a witness that has never been written, and whoever writes it will find the tool
absent on 26.04 and should say so in the requirement list at the same time.

## No hosted CI, by policy — and the hook that enforces it

The project's validation rule was settled: **no GitHub Actions, no hosted CI of any kind; every static check
runs locally.**  It is now machinery, not just a preference:

* `hooks/pre-commit` (tracked; installed per clone with `scripts/install_hooks.sh`, which sets
  `core.hooksPath`) runs the `pytest.sh` preflight's gates at commit time: compile every digest-covered `.py`
  in memory, `bash -n` every digest-covered `.sh`, resolve every local import — all fatal — and print
  `check_names.py`/`check_attrs.py` as WARNINGs, fatal-advisory split identical to the runner's.  Coverage
  comes from the one `code_files()` definition, so the hook validates exactly the set a bundle's digest
  covers.  It is a pure parse — no venv, no network, nothing executed from the tree.
* the hook treats a `.github/` directory as a **fatal finding**: the policy cannot drift in by someone adding
  a workflow file quietly.
* `docs/testing.md`'s old "Continuous Integration" boilerplate (Xvfb, headless CI) is replaced by the policy
  section; headless *lab* runs arm with `--setup-only` instead.

The value showed up within the hour, statically: the first version of `act()`'s new `below=` anchor matched
the anchor's **last word**, and on the Sound page that word (`volume`) first appears inside `Output volume`
at y 291 — above both `Amplification` rows — so `below="Input volume"` would have picked the sink's row for
the source switch, the same wrong-row bug one level up.  The anchor is now found as a **phrase** through
`find_phrase`, the same locator the slider machinery already proves works on those two rows every run.

## The amplification module's first run: two failures, both the harness's, and one box to clean up

`~/logs/sound-amp4.log` (10.17.90.120, 2 failed in 391.47 s):

* `NameError: settled_state is not defined` — the deployed tree predated the import fix in
  `test_sound_amplification.py`.  A deploy-digest mismatch in time, not in content: the batch started from
  the tree deployed minutes earlier, and the fix landed after that deploy.
* the locator gap the module was written to catch: `find_phrase` offered the **lower** `Amplification` row,
  the click landed at `[847, 655]` and wrote `amplification_source` — the input row's key.  The test failed
  as designed ("This is a locator gap: the item cannot be judged for the output device…") rather than
  inventing a product fault.

The run also left the box with `amplification_source: true`, because the test only ever restored the **sink**
switch — a restore that covers one of two twins is a leak.  `_restore_switches` now puts **both** back to the
default (off), in both tests' `finally`, and every press names its section through `below=SECTION_OF[which]`
(`sink` → `Output volume`, `source` → `Input volume`).

The volume module's confirmation run (`~/logs/sound-vol4.log`) was killed by its own 900 s budget mid-test —
the last completed action was correct (`server agreed after 1 read(s)`, the false WARNINGs gone), so the next
batch gives it 1800 s.  The box needs its default sink back at 40% (the batch left it mid-drive) before the
next measurement run.

## The compile gate caught a real one, and the hook caught three things about itself

`sound-amp5.log` (24.04): **both Sound modules refused to collect** — `Refusing to start: this checkout does
not compile. tests/cosmic-settings/test_sound_amplification.py:188: f-string: expecting a valid expression
after '{'`, pytest rc=2.  My own WARNING print put `!r` **inside** a dict comprehension —
`f"{ {w: left[w]['state']['value']!r for w in left} }"` — where it is not a conversion specifier but a syntax
error.  Zero GUI work spent, the file and line named outright: the gate earned its keep within one batch of
being written, and a grep over every shipped `.py` for `!r` inside a nested-brace f-string found no other
instance — the remaining `{ {` hits are legal dict comprehensions or the reboot modules' deliberate `{{`
escapes for shell templates.

With the fix in, the **pre-commit hook ran for the first time on a real commit** and produced three findings
about itself, all fixed in the same pass:

* the elapsed-time echo used `${SECONDS - START}` — not bash arithmetic, "bad substitution" printed after an
  otherwise clean pass; arithmetic is `$((SECONDS - START))`;
* the advisory attrs WARNING printed two `crops.append` findings that were **false positives**: in
  `harness/screenshots/screenshot.py`, `crops` is a `DisplayCrops` in one function (from the annotated return
  of `crop_displays(...)`) and a named `list[DisplayCrop]` container in another.  `check_attrs.py`'s own
  docstring already promises that exact name is silence, but the rule's container half was dropped at the
  call site — `_bindings` returns the container-name set and `main()` unpacked it as `_containers` and threw
  it away.  `check_tree` now takes it and silences names that are both class-bound and containers.  This is
  exactly why the checker's findings are advisory and why an advisory that cries wolf is one rebase away from
  being deleted;
* a self-inflicted git lesson: the first commit message was passed to `git commit -m` with backticks, so
  bash ran parts of it as command substitutions before git ever saw them — messages go through `-F -` with a
  quoted heredoc, full stop.  The fix was amended in, which rewrote an **already-pushed** commit; the push
  went back with `--force-with-lease`, which is only safe because this repo has one author and the remote
  tip was my own broken commit minutes old — not a move to make a habit of.

The hook then ran green on the amended commit: `pre-commit: OK - compiles, shell parses, imports bind;
advisory checks quiet (2s)`.  Two seconds per commit for the preflight that used to cost a wasted lab batch.

## Amplification is green with two witnesses — and the Input row started printing a number the server cannot produce

`sound-amp6.log` (10.17.90.120): **2 passed in 246.86 s**, and every claim in it is read from state:

* **the anchor works.** With `below="Output volume"`, the click aimed at the upper row — `[847, 447]` — and the
  verdict line reads `keys amplification_sink='false' -> 'true' and amplification_source='true' -> 'true'; the
  click reached the ['sink'] switch`.  The source key was `true` before the run — deliberate: the box still
  carried the `amplification_source: true` that the amp4 run leaked, and the module's own `_restore_switches`
  was expected to clean it.  After the module: both keys `false`.  The leak was repaired by the test that
  caused the class of it, which is what a restore is for.
* **the ceiling, both states, page and server agreeing.** `ceiling with amplification off: row 100, sink 100%;
  with it on: row 150, sink 150%`.  One press each at `[1395, 303]`, and the amplified row number (`150`)
  matched the sink's highest channel (`150%`) — the checklist's `Allows raising the volume to 150%` claim is
  now witnessed twice at once, which no earlier run of this harness had ever done at the amplified end.
* the WARNINGs this run printed were **true**, which is the point of fixing the false ones: at 150 the row's
  pixels show `fill [1185,291,220,24] groove None` — the groove is gone because the fill spans the whole track
  — so `track_complete: False` and the press tier correctly refused to aim the restore.  The drag cascade then
  undershot three steps in a row and the test said so: `left at 27%, it was at 40% before this test
  (restore reached=False, value=27)`.  The box really was left at 27%; the harness is now honest about its own
  aiming gap at the far end of a fill-only track.

`sound-vol6.log`: **3 passed, 1 skipped in 689.56 s.**  Independence held in both directions —
`aimed at 47: its own sink 27% -> 47%, the other source 85% -> 85%` and the second direction aimed while the
sink stayed put — and `restored to 27% for the sink (server agreed after 1 read(s))` confirms the
`settled_state` ordering.  Two new measurements need a probe before anyone writes a test around them:

* the **Input volume row printed 345, 365, 385** while the source itself sat at 85–100% — pactl's source caps
  at 100%.  The input test then skipped exactly as designed (`the row reads 385, past the 100 this harness
  measured as the track's end - ... aiming would be a guess`), and the independence direction still counted,
  because the server did move 85% -> 100%.  My first reading of the evidence — "the no-press survey read no
  such number anywhere on the page" — was **wrong, an artifact of my own grep filter**: the survey had seen
  `385` all along (x 1147, y 553, conf **70.1**), and its coordinates name the mechanism: the mic icon, itself
  OCR'd as `&` at x 1125, fused its right edge onto the printed `85`, whose word box then begins at x 1147,
  just left of the track at x 1185.  One low-confidence OCR word, persistent across runs and re-reads, not a
  widget and not a product fault.  A lesson about reading logs: a filtered grep is a question with a pre-chosen
  answer, and it nearly sent me hunting for a phantom widget instead of gating the confidence.
* the input restore then genuinely failed to land (`restore reached=False value=75, settled=False after
  10 read(s)`) and the WARNING reported the source at 75% — a true warning about a box left wrong, again the
  behaviour the earlier fixes demanded.  Box cleanup after the batch: `pactl set-sink-volume …analog-stereo
  40%` and `set-source-volume …85%`, followed by a no-press Sound survey (`~/logs/sound-survey2.log`).

## A confident wrong number: OCR fuses an icon, the model segments it, and the reader's order flips

The `385` survived the plausibility guard, and then survived the confidence gate too.  `sound-vol7.log`: the
input test's deliberate re-read read `Input volume & 385` again — the same fused word, not one bad crop, so the
guard's "re-read once" tier did exactly what it was built to do and reported the reading as unusable.  The gate
that followed (`OCR_DIGIT_CONF = 80`, one digit word believed only above it) was deployed and `sound-vol8.log`
still printed `value 385 read by OCR`: on that capture the fused word's confidence sat **above** the threshold.
Confidence cannot separate a clean `85` from `385`, because to tesseract they are one word.

What settled it was the bundle, not another guess.  Bundle `20261225T063127Z-0212b7` already contained the
model's answer for the same crop, same call shape (`items/…Input_volume.value.reread.value/verify`): the enlarged
row shown to the model returned

    response: The number displayed next to the microphone icon, situated between the "nput volume" text and
              the slider bar, is clearly visible.
    ANSWER: 85

The server said 85, the model said 85, OCR said 385 — and the mechanism is segmentation, not confidence: OCR
cannot cut a microphone icon away from the number next to it, and the model can.  So `slider_value` now asks the
**model first** and keeps OCR as the fallback tier (single digit word, conf ≥ 80), with every old refusal kept;
the model has read every printed number it was asked about on these rows (85, 100, 150, 0, 50) correctly.  The
answer parse takes the **last** number in the reply, so a stray digit in the model's reasoning sentence cannot
become the value.  And the `_plausible_value` guard stays as the second net: it is the run-by-run evidence that
the guard is what kept vol6/vol7/vol8 from aiming at the phantom, and a reading path can regress again.

`slider_value`'s old docstring justified OCR-first with "the thing being read is text" — true, and the wrong
ordering anyway: text is not only text when an icon sits next to it.  Every inversion in this harness so far has
come from a measurement that named the mechanism; this one came from a bundle artifact written by the very run
the phantom corrupted.

## The Balance row, probed before tested — and this server never prints `Balance:`

`probes/sound_rows.py --balance` (`~/logs/sound-bal1.log`) drove the row the probe had measured
(track `[1187, 390, 167, 24]`, complete, disc centred at ratio 0.497) with presses at fractions 0.3 / 0.7 / 0.5,
and both questions answered cleanly, separately:

| press | the control (pixels) | the product (`pactl` channels) |
| --- | --- | --- |
| 0.3 (x 1237) | disc 1270 → 1236, ratio 0.497 → 0.293 | `{37, 37}` → `{front-left 37, front-right 31}` — the **right** channel dropped |
| 0.7 (x 1303) | disc 1236 → 1302, ratio → 0.689 | `{37, 31}` → `{31, 37}` — the lean crossed to the other side |
| 0.5 (x 1270) | disc 1302 → 1269, ratio → 0.491 | `{31, 37}` → `{37, 37}` — centred again |

Three facts for the test writer, all from this one probe:

* **the witness is per-channel percents, never the `Balance:` line** — the parsed `balance` stayed `None`
  through every press because this server does not print that line at all.  `harness/cosmic/audio.py`'s
  docstring had claimed the opposite from an untouched-box reading (`Balance: 0.00`); the probe falsified it
  and the docstring now says what the press measured.
* **the row prints no number** — the enlarged crop answered `ANSWER: NONE`, the words are
  `Balance Left … Right` — so there is no target for `set_slider_value`, and the aim has to be a fraction of
  the pixel-measured track.  That became `press_slider_fraction` (public, same no-blind-aiming rule: press only
  when the track is complete), which the probe had been duplicating.
* **the peak channel is preserved** (37 stayed the max through all three presses) — the balance-vs-volume
  invariant the test asserts: balance redistributes, it does not raise.

The test file that came out of it (`tests/cosmic-settings/test_sound_balance.py`, two tests for the checklist
item's two claims) needed one correction caught in static review before it ever ran: its "did the volume drag
move" check compared the settled **mean** channel percent against the row's number, and with the balance leaning
those legitimately differ — a row at 50 over channels 50/44 means 47, and a tolerance wide enough to survive
that would be too wide to notice a drag not landing.  The check moved to the loud channel moving toward the
target.  A mean lies about balance in two directions now, and both were caught only because the first docstring
bullet about means was already written down.

## The system76-power suite on 26.04 after the rebuild: the integrated finding corroborated, and a GUI half that never opened the page

`artifacts/20261225T063640Z-4e05f3` (run spans reboots; resumed segments in `resume/pytest-output.log`):
**25 passed, 15 failed, 13 skipped** of 53.  Everything brightness-related is green on 26.04, including
`test_brightness_preserved_across_reboot` and `cli.graphics_power` (the `graphics power off` wedge that
failed in the pre-rebuild 26.04 run `20261221T182038Z-004ef6` did not recur), and 11 of 12 CLI graphics
transitions.  The 15 failures sort into exactly two causes, neither of which is what the summary bar looks
like:

* **product finding, now seen on two installations — `graphics integrated` selects `compute`.**  All three
  failing transitions are *to integrated*, and the bundle's command records are identical each time:
  `graphics` answers `hybrid` (or `nvidia`/`compute`), `graphics integrated` runs with **rc=0** taking 17.5 s,
  and the following two queries both answer **`compute`**.  Three attempts, six confirmations, no timing
  explanation — and the pre-rebuild box of 2026-12-21 had recorded the same "every `->integrated` transition
  ending in compute" before the reinstall, so this is consistent across two 26.04 installations and absent
  on the 24.04 machine.  "Regression in `system76-power 1.2.8~…~26.04`" and "this hardware's firmware has no
  integrated state" still cannot be separated from two boxes; recorded as a finding with its repro line
  rather than guessed.  A second consequence is honest bookkeeping: `integrated_to_nvidia` and friends
  "passed" while their precondition query said `compute` — they ran off a state the previous failure had
  left, which is the suite's leniency, and those passes do not witness integrated.
* **harness gap — the GUI profile machinery never opened the Power page on COSMIC 26.04.**  The five
  `cli_profile_reflected` failures and the failing `gui.power_profile_transition` cells share one frame of
  evidence: the bundle's full-screen capture at the moment of the model read shows **no Settings window at
  all** — just the desktop with a "Do Not Disturb" notification panel open in the top-right corner.  The
  hardcoded per-flavor chip coordinates (`flavor.get_profile_coords`: battery y 0.12, balanced y 0.165,
  performance y 0.21, all x 0.955) were clicking inside that panel.  The pattern the numbers showed before
  the frame did — transitions *to balanced* "verified", transitions to anything else not — is an artifact of
  other steps moving the profile, not of a working click, and those passes count as nothing.  This is the
  Ubuntu-era open-by-indicator-click path meeting a COSMIC page it was never pointed at, and it is fixed the
  way the Sound page was: **probe the page first** (what the 26.04 Power page really holds), then drive it
  with the machinery that reads pages, not with stored coordinates.
  Related but separate: five consecutive attempts inside one item failed the active-display crop with
  "could not determine active display" while a manual re-run of the same call seconds later worked — the
  GTK handshake window in `get_display()` had a 250 ms budget and COSMIC 26.04 under suite load exceeded it.
  Raised to 1500 ms; the poll still exits the instant the monitor is known.

Two tooling facts worth having written down: 26.04 ships **no `powerprofilesctl` binary**, yet
`net.hadess.PowerProfiles` is on the system bus **owned by `system76-power` itself** (`:1.9`,
`com.system76.PowerDaemon.service`), and the CLI path the harness actually uses — `system76-power
profile` — works, which is why `test_power_profiles_can_be_queried_and_set` passed.  The checklist's
predicted tool is absent while its function is present: a packaging fact about the release, not a missing
feature.  The 13 skips are the GNOME-extension reflection items and the GUI graphics transitions, as on the
other boxes.

Ordering note the run settled by accident: the suite's own cleanup (autologin off, idle timers back) had to
finish before the box could be re-armed for GUI work — `scripts/watch_and_arm_gui.sh`'s marker-based wait is
exactly that ordering, and the 26.04 box was back to READY with the idle keys `None` minutes after the run.

## Balance and the input-volume claim go green on 24.04, and the model-first value read proves itself

`artifacts/20261225T092223Z-f356d0` and `20261225T092039Z-346564` (logs `sound-bal3.log`, `sound-vol10.log`):
**balance 2 passed, volume module 4 passed**, box left at exactly the baseline (sink 40/40, source 100%-base
with the 85% source restored, amplification keys `false`).  Both runs fixed a fault of mine found by reading
a failure against the source, not against a product claim:

* **balance** (`sound-bal2.log` → `sound-bal3.log`): the first version asserted "the middle of the track
  centres the channels" **without ever pressing the middle** — the loop ended at 0.7 and the settle timed out
  on an actuation that was never sent.  With the press added the whole cycle is witnessed in one log: presses
  at fractions 0.3/0.7/0.5 move the disc 1270→1236→1302→1269 with the pixel ratio tracking 0.497→0.293→0.689→0.491,
  channels lean and re-centre, and the finally-restore needs no WARNING.  The per-channel preservation half
  (balance must not move the peak channel) passed on its own merits already in bal2.
* **input volume** (`sound-vol9.log` → `sound-vol10.log`): the model-first value read worked as designed from
  the first run — `value 85 read by the model (OCR row words ['&', '385', 'volume', 'put'])` — the OCR fusion
  with the mic icon is still printed, now as evidence rather than as verdict.  vol9's failure was **this
  harness's reach, not the row's**: the drag's button-down landed 73 px off the handle, the press-jump moved
  the value before the drag, and the halved-gain cascade stopped at 47 while aimed at 60 — with row and
  server agreeing at **every step** (24/24, 33/33, 47/47).  The verdict was rewritten to witness the item's
  actual claim: row and device must move together and still agree afterwards, and the aim tolerance is
  asserted only when the machinery reports it landed.  vol10 then passed the input half outright:
  `Input volume aimed at 65: its own source 85% -> 65%, the other sink 20% -> 20%` — cross-device isolation
  witnessed too, since the output row's test had left its sink at 20.

## The 26.04 panel applet, mapped by effect: the checklist item lives on the battery icon

The checklist item validates a profile change **through the panel applet**, so re-driving it through the
Settings page would have witnessed the wrong thing — the correction mattered, and the probe went to the tray.
Icons have no OCR names, so the 26.04 tray was mapped by **click + frame-diff** (the same rule as every
unnamed control): clicking candidate icon points and measuring what menu grows.  The map, each entry
confirmed by a changed-pixel count and the daemon's answer:

* **battery applet, frame x 2463 (norm 0.9627)** — the 578 px quick menu: `Battery / Balanced / High Performance`
  rows with a check beside the current one, display and keyboard brightness sliders, a discrete-GPU notice,
  "Power & Battery settings...".  This is the applet the checklist means, and it holds exactly the three
  profiles.
* **notification, x 2497** — a 150 px Do-Not-Disturb style menu.  **x 0.955 — where the 24.04 flavor aims —
  lands beside these**: the stored clicks of the failed 26.04 run were toggling *this* menu, which is the
  "notification panel" the bundle frames showed.  No re-measured y at that x could ever have hit a profile
  row: on this release the rows are not in that menu at all.
* **power-button icon, x 2529** — session-only menu (Settings... / Lock Screen / Log Out / three icons);
  no profiles despite the name.  The SoM+model pass independently named this icon correctly.

The frame pixel said 2463; what made that certain was the **second geometry fact**: on this box
`driver.click_at` normalizes against the **primary output** (the sweep resolved src=dst=(2560,1440)) while
frames span every output (4267).  A first mapping pass read icon positions in frame pixels (tray segment at
the right edge of each output) and clicked at frame/4267 fractions — those clicks landed on the *primary's*
tray segment after all, which is why menus kept appearing while crops at the frame's right edge showed
nothing: the clickable segment, and the 578 px applet menu hanging off it (frame x 2200..2560), are the
primary's.  Frame-reading the tray of the *far* output and clicking its pixels-over-frame-width is a quiet
half-click-space error, worth remembering for any multi-output box.

`harness/platform/popos/pop26.py` (new flavor, matches `pop-26.04`) opens the battery applet at norm 0.9627,
and `Coords.POP_26` carries the measured row bands — **Battery 0.090..0.120, Balanced 0.130..0.150, High
Performance 0.160..0.190, dead zone 0.20+** — measured by the same daemon-witness procedure that produced
POP_24's numbers (CLI-reset to `battery` AND `performance` per y, `system76-power profile` read back).  The
first flavor version's provisional y values (frame reads of the opened menu) were right for two rows and in
the dead zone for the third: the frame estimate needed the daemon sweep, exactly as POP_24's comment says.
`scripts/measure_menu_rows.py` itself then false-failed its own gate on this box — "changed fraction 0.0001
in (2913,13,4267,617)" while the menu was opening at x 2200..2560 in the same second — because `menu_box`
scales the click's norm by the **frame** width and COSMIC normalizes clicks against the **primary**: the same
class as the scale bug its docstring already records, one dimension further.  `menu_box` gained
`click_width`, the sweep passes `src[0]`, and single-output behaviour is byte-identical.

Two mechanics facts recorded while mapping, both now visible in the flavor's favour: the center dismissal at
(0.5, 0.5) *does* close this applet (frame x 1280 after primary normalization — clear of the menu's 2200
edge; a first scare that it sat 67 px from the menu came from comparing with frame, not click space), and a
second click on the applet icon is a clean toggle-close.  `locate()`'s verify contract was re-learned the
hard way during the mapping: it must **click** (a diff-only verify can never pass), and `mouseto` takes
normalized percentages — pixel coordinates are silently clamped to 1.0, which produced two "nothing opened"
probes before the mechanism was read.

## The 24.04 box grew a second monitor, and the geometry model broke in two places

`./pytest.sh cosmic-settings` on the 24.04 box refused to start: **"Refusing to start: the desktop did not
respond to the harness"** (changed fraction 0.0001).  The refusal was correct behaviour and the desktop was
fine — the harness's own frame/click-space model was not.  `cosmic-randr` shows why: the box now has **two
enabled outputs**, `HDMI-A-1` (ViewSonic VX2370, 1920x1080, scale 1, position 0,0) and `eDP-1` (3840x2400 at
scale 2, moved to position 1920,0), and `/sys/class/drm/card1-HDMI-A-1/status` says `connected`, so this is a
real lab change, not a leftover config.

Two separate bugs followed from it:

* **the preflight measured a box on the wrong output.**  Its report read
  `frames: 3840x1200 px = 1920x1080 click space at 2.0x scale` — a scale factor invented from a width ratio,
  when 3840 is really *two 1920-wide outputs side by side*.  The click therefore built its menu box at frame
  x 2591..3840; probing the same click afterwards showed the menu opening at **1560..1920** (icon highlight
  at 1812,0,40x32) — a thousand pixels to the left, on the output the click actually reaches.  A COSMIC frame
  is the **logical union** of the outputs while a normalized click is a fraction of **one** output, and this
  is the same class as the 26.04 `menu_box` bug found the same day; `clicked_output_rect()` now asks
  `cosmic-randr` (via `harness/display/randr.py`, which already models positions, scales and the frame
  origin) which output the resolved geometry belongs to, `layout_note()` prints the arrangement instead of
  inventing a scale, and `menu_box()` takes the rect.  With the fix the same preflight reports
  `changed fraction in (1295, 16, 1920, 520): 0.2145 — OK`.
* **`logical_resolution()` returned 960x540 — a panel size belonging to no output.**  `scale_factor()` took
  the first `Scale:` in the `cosmic-randr` dump (200%, the eDP) and `cosmic_output_mode()` took the first
  current-mode line (1920x1080, the HDMI — which came first that run); the geometry matched a mode, got
  divided by the *other* output's scale, and the flavor's `coord_source` — which scales every stored
  coordinate in a run — reported half the click space.  Which output wins each scan depends on listing order
  (a later call in the same session returned `scale_factor: 1.0`), so the answer was a coin flip.  It now
  answers from the structured per-output parse, matching the output whose logical size or physical mode *is*
  the resolved geometry, and falls back to trusting the resolver rather than mixing two outputs' numbers.
  The scan-based path survives only where `cosmic-randr` cannot describe the session (the GNOME/X11 boxes).

Two things the episode is worth keeping straight.  The stale content inside the preflight's own frame — a
Sound-settings window and an applet menu under a clock reading *Dec 28* on a box that booted Dec 24 — is the
project's known **stale repaint**, not evidence: two fresh captures 3 s apart showed both panel bands live and
both clocks agreeing.  And the second monitor is not only a hazard: `setup_requirements` lists "the Displays
items need a second enabled output" as an optional requirement, so this box can now run items the single-panel
boxes could not.

### 33 skips that contradicted the harness's own evidence

The `cosmic-settings` suite on 24.04 reported `skipped: 33, not_run: 0`, while the lines above it in the same
log read `Screenshot OK: 3840x1200` and `changed fraction in (1295, 16, 1920, 520): 0.2147 — OK: the desktop
responds to the harness`.  Every test skipped with one reason: `desktop is '', not COSMIC`.

That is `harness/cosmic/capability.py` reading `XDG_CURRENT_DESKTOP`, which describes the environment the
**caller** was started with — and an ssh-driven run has none.  The suite's own gate declared the box "not
COSMIC" one line after the same run had driven its panel.  A skip that contradicts the harness's own
measurements is a tooling gap, and it cost a full-suite re-run for the third time today; worse, the reason
sounded like a fact about the box.  `cosmic_session_evidence()` asks the desktop instead of asking the caller:
`pgrep -x cosmic-comp` (the `-x` lesson from `settings_running`, where `-f` once matched the harness's own ssh
command line and made a dead window look alive), alongside the checks that already existed — a user Wayland
socket in `/run/user/1000` and `cosmic-randr` listing enabled outputs.  The env var still counts when present;
the problem is reported only when neither way of knowing holds.

### The frozen output, and why the click had to move to the other one

"Both outputs are live" was wrong, and the correction matters.  Captures hours apart showed the **HDMI panel
band frozen on a future date that kept advancing**: `Dec 28 11:35 AM` in the preflight frame of the morning,
`Dec 28 06:06 PM` in a frame taken late in the day, while the eDP band read the correct Dec 25 time in the
same frames.  A surface that repaints cannot show a date three days ahead of the box's clock, so the HDMI
output's composition is stale — the compositor hands that output old pixels.  That is what the harness kept
measuring as `changed fraction 0.0001`: the click at `0.955` normalized against the HDMI output (it sat at
the layout origin, so it was the output the geometry resolver reported and the output `dotool` reaches), and
no amount of clicking a frozen surface changes a frame.

The lab fix is an arrangement change, made with the desktop's own tool and recorded here:

```
cosmic-randr position eDP-1 0 0        # the live panel: 3840x2400 at 200%, logical 1920x1200
cosmic-randr position HDMI-A-1 1920 0  # the stale one, kept enabled for the Displays items
```

(Order matters: asking for `eDP-1 0 0` while HDMI still occupied 0,0 made COSMIC **snap** the eDP to
`0,1076` to resolve the overlap, so the intended layout needs the other output moved first — measured, not
theorized.)  The same preflight then reported `geometry: 3840x2400`, `coord_source=(1920, 1200)`, `the click
belongs to the output at frame (0, 0)..(1920, 1200)` and **`changed fraction 0.2557 — OK`**, which is the
arrangement every stored 24.04 coordinate was measured against, so `Coords.POP_24`'s rows apply again.

Two reporting bugs surfaced in the same pass and are fixed in `gui_preflight`: the layout line printed
"clicks are fractions of one output (3840x2400)" — the physical mode, when clicks normalize against the
**logical** 1920x1200 — and `clicked_output_rect()` only matched an output by logical size, so with the
resolver reporting a physical mode it fell through to "first output" instead of naming the one the geometry
belongs to.  Both now take the flavor's coordinate space, which is the thing a click is actually a fraction of.

## The 26.04 checklist's power items, verified through the panel applet: 12 passed, 0 failed

Two runs on the 26.04 box, both with the flavor's stored applet geometry (`pop-26.04`), both witnessed at the
daemon (`system76-power profile`) and not by a screenshot:

* **The stored coordinates, validated by effect** (`~/logs/pop26-validate.log`): for each of
  `battery`/`balanced`/`performance`, the daemon was first forced to a *deliberately wrong* profile, then the
  flavor coordinate was clicked, then the daemon was read.  All three landed on their named row — the printout
  said `0/3` because my check compared the witness text (`Battery`) against a lowercase name; the clicks were
  right and the comparison was wrong, and the harness's own case-normalizing witness has always handled it.
* **`tests/system76-power/test_gui_profile.py`** (bundle `20261225T132123Z-a7f8d2`, `~/logs/gui-profile-2604.log`,
  17 min 43 s): **1 failed, 11 passed, 12 skipped**.  The 12 skips are the graphics rows — this applet has only
  three profile rows and no graphics section, and the flavor says so with `supports_graphics_switching()` False,
  so on 26.04 those checklist items stay CLI-covered (where the integrated→compute finding lives), not silently
  claimed as GUI-verified.  The single failure was not a profile item at all: it was *reading the applet back*,
  `gui.power_profile_detect`, "could not determine active display; pass active_index explicitly", five attempts
  in a row — `crop_active_display()` asks the window resolver where the compositor mapped a transient 10x10
  window, and on a two-output COSMIC box that answer is unavailable.

The fix follows the rule measured on both boxes today: a normalized click belongs to one output, and the tray —
and every menu hanging off it — is drawn on the output at the **layout origin**.  `_resolve_active_index()` now
falls back to that monitor when the window resolver says nothing, and says so on stderr so the bundle records a
stated guess rather than a measured fact.  Re-running only that item (bundle `20261225T160416Z-949853`):

```
[capture] the window resolver found no active display; cropping monitor 0 of 2 - the output at the layout
          origin, which is where COSMIC's panel tray and its menus are (measured 2026-12-25 on both COSMIC boxes)
[detect_from_ui] attempt 0 detected: balanced
1 passed in 254.77s
```

So the checklist's "change the power profile in the panel applet" items are now **verified on 26.04 through the
applet**, not through the Settings page, which was the requirement.  A full `./pytest.sh system76-power` re-run
at this digest follows to put the CLI items and these GUI items into one bundle.

## The 26.04 full-suite run, triaged: 3 product failures, 9 of the harness's own making

`./pytest.sh system76-power` on 26.04 at digest `fa1b2d32` (bundle `20261225T161001Z-41df70`, 53 items):
**28 passed, 12 failed, 13 skipped**.  The skips are the graphics rows this applet does not have.  The
failures split cleanly, and the evidence for the split is in the run's own log:

* **Product (3):** `test_graphics_transition[hybrid_to_integrated]`, `[nvidia_to_integrated]`,
  `[compute_to_integrated]` — `actual: compute` in each, the third time this has been witnessed on two
  installations of 26.04.
* **The harness (9):** `test_cli_profile_reflected` ×4 plus its aggregate, and
  `test_gui_perf_profile_transition` ×4.  The log lines of one failing GUI item say it directly:

  ```
  [open_power_settings] src=(1707, 1067)                      <- the resolver answered the eDP this time
  [set_power_profile_gui] clicking profile performance at (0.9627, 0.175)
  [transition_perf_profile] CLI profile after: balanced (target=performance)
  [detect_from_ui] attempt 0 detected: balanced
  ```

  `0.175` is the Performance row measured against a **1440 px** HDMI output; applied to a **1067 px** eDP it
  lands between rows.  The daemon never moved, and the visual read reported the unchanged profile — a correct
  witness of a click that missed.  Nothing here indicts the product: the same box, idle and on AC
  (`/sys/class/power_supply/AC/online = 1`, battery 100%), applies `battery`/`performance`/`balanced` five times
  out of five to the daemon.  So 9 of those 12 are the click-space/tray-output problem above, witnessed inside
  the run rather than inferred after it.

## Item 7's mode half: the skip was the fixture's premise, not the product

Two items of the otherwise green 24.04 COSMIC run skipped with `clicking 'Dark' reported witnesses moved 0,
config keys 0 and com.system76.CosmicTheme.Mode/v1/is_dark is still unset`.  Probed on the live box, and the
page itself answers:

```
Desktop > Appearance
  [switch]  Automatically switch between light and dark modes
            Switches to light mode at next sunrise
  Mode      ✓Dark    Light
  Dark theme  COSMIC Dark  [Edit]  <theme cards>

act('Dark')  -> False | 'Dark': witnesses moved 0, config keys 0 (hover only)   | is_dark = None
act('Light') -> True  | 'Light': witnesses moved 0, config keys 97              | is_dark = false
```

The release default on this box is **dark with no key at all**, so "the key is unset" does not mean "clicking
Dark will change something" - it means clicking Dark hits the already-selected button.  The test file's own
docstring says exactly that ("clicking the already-selected mode writes nothing ... click the other one"), and
the `mode_state` fixture wasn't following it: it clicked `Dark` to *establish* a starting mode.  Fixed: the
fixture tries both labels and lets the witness decide which one established a mode, and its skip reason names
both attempts.  Re-run at digest `021039da`, bundle `20261225T232624Z-11b058`: **2 passed, `Run status:
passed`**.

The re-run also exposed a quieter problem in that fixture's cleanup.  One mode click writes **~97 config keys**
(the whole `com.system76.CosmicThemeBundle.cosmic-light.*` and `CosmicTheme.Light` families materialize), and
the fixture deleted only `is_dark` - leaving ~96 keys behind to change what every later item's config diff on
that box reports.  It now snapshots the tree, removes everything the establishment click created (`[cosmic]
establishment cleanup: removed 95 config key(s) that the Light click created`), and warns about any pre-existing
key it cannot put back.

Two things recorded rather than hidden.  My own probe left that light-bundle family on the box (its config tree
went from a couple of dozen files to 112), and a mode switch leaves the other mode's bundle behind even after
switching back, so some of that residue is inherent to using the control at all.  It does not invalidate
verdicts - every item diffs the tree between its own before and after - but it is why this box's tree is bigger
than a fresh install's.  The state that matters for the tests was put back: `is_dark` is unset again, which is
the state the box was found in.


The same 26.04 box, the same arrangement, the same coordinate, two different results on the same day:

```
arrangement (unchanged all day, `cosmic-randr list`):
  HDMI-A-1  2560x1440  mode 2560x1440  scale 1    @ 0,0       frame rect (0,0)..(2560,1440)
  eDP-1     1707x1067  mode 2560x1600  scale 1.5  @ 2560,0    frame rect (2560,0)..(4267,1067)
  frames: 4267x1440 px = the logical union

morning:    click (0.9627, 0.0097) -> battery icon at frame x 2463 on HDMI, menu at 2200..2560
            validator 3/3 against the daemon, `test_gui_profile.py` 11 passed / 1 failed / 12 skipped
afternoon:  same click -> icon highlight at frame 4190..4229 (**local 1643 of 1707 = 0.963**),
            359 px menu at 3908..4267 — on the **eDP**
            preflight: `changed fraction 0.0000 in (1747, 13, 2560, 617)` -> "the desktop did not respond"
```

Between the two, the box went through a graphics-mode cycle (`hybrid -> nvidia -> hybrid`, both witnessed) and
a reboot with re-arming.  What COSMIC normalizes a click against evidently moved, and `cosmic-randr xwayland
--primary HDMI-A-1` did **not** move it back — the click still drew on the eDP, while the harness's resolver
meanwhile started reporting the eDP (1707x1067) instead of the HDMI, so the two could disagree in either
direction.  `get_display_resolution()` itself is unstable on this box: it answered 2560x1440 in one run and
2560x1600→1707x1067 in the next, because GDK's answer and the `cosmic-randr` fallback answer name different
outputs.

So a resolved click space is a **hypothesis**, and the harness has to test it, which is what the two tools that
already exist are for.  What was missing was that when they refused, they refused *wrongly*: "the desktop did
not respond" for a desktop that was answering on another screen.

* `locate_effect()` (in `scripts/gui_preflight.py`, used by the measurer too) compares the before/after frames
  once per output and says where the click's effect actually appeared, with the whole-frame fraction, so
  "changed, but not where I looked" is now distinguishable from "changed nowhere".
* `gui_preflight` passes that case with the mismatch stated, naming the output and pointing at
  `measure_menu_rows.py`: the desktop is drivable, and blocking a suite whose other items do not touch the tray
  would be the wrong remedy.
* `measure_menu_rows` no longer refuses in that state: it measures the rows against the output the click
  landed on and prints `measured on output: <name>`, because a band is a fraction of *that* output and the
  stored coordinates are only valid while the tray is drawn there.

The same rule explains the 24.04 arrangement change from earlier today: the HDMI output's panel band was a
**frozen surface** (its clock read *Dec 28 11:35 AM* in the morning frame and *Dec 28 06:06 PM* in an evening
one, while the eDP band kept correct time), so clicking on that output could never be witnessed at all,
whatever the coordinates said.

## Two drivers on one desktop: a run I had to throw away, and the guard that came from it

While the 26.04 box was still running `./pytest.sh system76-power` (bundle
`20261225T215842Z`-class, the third full-suite attempt), I launched a `gui_preflight` +
`measure_menu_rows` sweep against the same box.  Both drove the same pointer: the sweep opened
the tray and set profiles while the suite was switching profiles and reading them back.  The
suite finished with a normal-looking verdict table - passed/failed counts, no anomalies - and is
**unusable**.  I am discarding it, and this is the finding, not the bundle:

* a second driver on a desktop is a *silent* correctness failure.  Nothing in the harness, the
  report, or the audit could see it afterwards, because every witness the suite reads is a real
  system witness - it was just answering a different driver's clicks;
* the operator (me) is the one who caused it, by running two things at once, which is exactly the
  kind of mistake a check should make impossible rather than document.

The run marker already existed for a different question - "should the boot-time recovery tear this
setup down?" - and its answer is the right definition of "a run is in progress": stamped with the
**current** boot id and refreshed within the marker's age window.  So:

* `recovery.suite_is_running()` returns that marker, or `None` for a marker left by a dead run or an
  earlier boot (so it never blocks a first run on a fresh boot);
* `recovery.refuse_if_suite_running(what)` stands in front of the two standalone click drivers,
  `scripts/gui_preflight.py` and `scripts/measure_menu_rows.py`, and refuses with the run directory,
  the pid, how fresh the marker is, and the `--allow-concurrent` escape hatch;
* self-tested in `tests/test_reboot_ladder.py`: a live marker blocks, a marker from another boot does
  not, a day-old marker does not, the refusal names the run and the override, and the override warns.

## The 26.04 box now runs one output, and the row sweep says why that is the honest choice

`measure_menu_rows.py --y0 0.08 --y1 0.30 --step 0.01` was run against the 26.04 desktop while
COSMIC was normalizing clicks against **eDP-1** (1707x1067, the 1.5x panel).  It reported:

```
 click_y              from battery          from performance  row
  0.0800          battery->battery  performance->performance  (no row)
  ...
  0.3000          battery->battery  performance->performance  (no row)
measured on output: eDP-1 - the output COSMIC normalized the open click against, found by frame diff
battery / balanced / performance  -> never reached: MISSES its row
```

Every y in the swept range is a no-op on that output, including the three stored coordinates.  The
open click did answer (the effect was found on eDP-1), so the menu was opening - it just has a
**different geometry when drawn on the scaled panel**, and a fraction of a 1440 px output is not a
fraction of a 1067 px one.  Combined with the drift measured earlier today - the same coordinate
drawing on HDMI in one session and on eDP in the next, which `cosmic-randr xwayland --primary` did
not move back - the two-output arrangement makes stored applet coordinates unreliable on this box.

That first reading deserves a correction, because the arithmetic does not support it.  The HDMI menu
is y 40..618 (578 px) and its rows sit at 0.19 / 0.28 / 0.37 **of the menu**; a menu drawn 359 px tall
on the 1067 px eDP would put those same rows at 0.108 / 0.139 / 0.169 of that output - within a few
points of the stored 0.105 / 0.140 / 0.175.  If the icon at 0.9627 on the eDP tray had been the battery
applet, some y in 0.08..0.30 would have hit.  None did, so **the tray's icon column is not the same on
every output**: what opened on the eDP was some other applet's menu.  That matters for any future work
here, because it means making the applet items resolution-independent is not a matter of storing
menu-relative fractions (a good idea on its own, and the numbers above are what they would be) - it
means **re-identifying the icon by effect on each output**, which is what the flavor's mapping procedure
already does on one output and would have to do per output.

So the lab arrangement for 26.04 is now **one enabled output**, HDMI-A-1 2560x1440 at 0,0 scale 1,
with eDP-1 disabled (`cosmic-randr disable eDP-1`), which is the arrangement the stored `Coords.POP_26`
fractions were measured against.  Verified by witness, not assumed:

```
cosmic-randr list:  HDMI-A-1 (enabled) Position 0,0 Scale 100% Xwayland primary: true
                    eDP-1 (disabled)
preflight:  frames 2560x1440 = 2560x1440 click space [HDMI-A-1]
            clicked (0.9627, 0.0097); changed fraction in (1747, 13, 2560, 617): 0.1596
            OK: the desktop responds to the harness
validator:  battery      performance -> click -> battery      HIT
            balanced     battery     -> click -> balanced      HIT
            performance  battery     -> click -> performance  HIT
            3/3 stored coordinates land on their named row
```

The multi-output coverage the second screen was added for - the two `test_display_rearrange` items -
lives on the 24.04 box, where it passed.  Keeping 26.04 single-output is a lab decision, recorded
here, and it is the reason the 26.04 power-applet items can be trusted again: the checklist item is
"change the profile in the panel applet", and it does not require a second monitor.

Owed: one clean `./pytest.sh system76-power` on that arrangement at digest `6ef65b0`, with nothing
else driving the box.

Two measurements that make the arrangement usable, and one more self-inflicted hazard:

* **The disabled output survives a reboot.** After the arming reboot, `cosmic-randr list` still reports
  `eDP-1 (disabled)` and `HDMI-A-1 (enabled)`, so the single-output arrangement outlives a suite's own
  multi-boot cycle - without that, a run would drift back into the two-output state halfway through.
* `pytest.sh --cleanup` on that box exited **4** while still doing its work: the marker removed, idle
  restored, sudo grant absent, and it reported `boot-time recovery unit: ENABLED - harness state is still
  on this machine`.  The non-zero code is the state it refused to tear down, not a failed cleanup - which is
  what made the next deploy's busy-check pass honestly instead of on a guess.
* `pkill -f "python.*pytest"` over ssh killed **its own shell**: the remote `bash -c` command line contains
  that pattern, so pkill matched the session running it and the ssh exited 255 while the target process went
  unharmed.  Same lesson as `settings_running`'s `-f` match on the harness's own command line, now seen from
  the other side; the fix on both sides is a pattern that cannot match its own text (`"[r]esume-run"`).

## A bare `pytest tests/` on a box **is** a run, and it cost a 24.04 chain to learn it

Two of my own chains overlapped on 10.17.90.120: one ran the harness's unit tests
(`.venv/bin/python -m pytest tests/ -q`), the other deployed, armed and started the 33-item
`cosmic-settings` suite.  The arming step answered, correctly,

```
Refusing: a pytest run is live on this machine; run this after it finishes.
```

and the suite then exited 1 against a box that had no user session to click on - only
`cosmic-greeter` was active, and `wait_for_session.sh` reported
`Error: WaylandConnection(NoCompositor)`.  Nothing was validated and nothing was corrupted;
the cost is a chain, and the lesson is that **a self-test run is a run**: it creates an
artifacts bundle (`20261225T235412Z-df264b` - which has no `test_report.txt`, the tell that
it is a unit-test run and not a suite), it stamps the run marker, and its `conftest.py`
arms the same idle/graphics/reboot protection.  Sequencing matters for it exactly as it does
for a GUI suite, and a unit-test chain is the easy one to forget because it never touches the
desktop.

Two things came out of it anyway:

* `arm_gui_session.sh`'s live-run check uses `pgrep -f '[p]ytest.sh|[p]ytest'` - the bracket
  form, so it cannot match its own command line, which is the form the rest of the harness
  should standardise on (see the `pkill -f "python.*pytest"` that killed its own shell above);
* the *marker*-based guards added today trusted a marker whose process might be long gone, so
  `suite_is_running()` now also requires the recorded pid to exist in `/proc`.  Measured with
  a reaped child in `tests/test_reboot_ladder.py`.  A killed run stops blocking within the
  same instant it stops being a run, instead of for the next 90 minutes.

## The clean 26.04 run on one output: 37 passed, 3 failed, and the nine were indeed the harness's

`./pytest.sh system76-power` on 26.04 at digest `c87129ab`, single enabled output (HDMI-A-1 2560x1440 scale 1,
`eDP-1` disabled), nothing else driving the box: bundle `20261226T000157Z-6a6f54`, **37 passed, 3 failed, 13
skipped, `not_run: 0`** over 53 items, one boot.

Everything the applet is responsible for is green inside the full suite this time:

```
[PASSED] test_gui_perf_profile_transition[balanced_to_battery]     [PASSED] test_gui_perf_profile_transition[battery_to_performance]
[PASSED] test_gui_perf_profile_transition[performance_to_battery]  [PASSED] test_gui_perf_profile_transition[battery_to_balanced]
[PASSED] test_gui_perf_profile_transition[balanced_to_performance] [PASSED] test_gui_perf_profile_transition[performance_to_balanced]
[PASSED] test_open_power_settings  [PASSED] test_detect_power_profile  [PASSED] test_cli_profile_change_reflected_in_extension
[PASSED] test_cli_profile_reflected[battery_to_balanced]  [PASSED] test_cli_profile_reflected[balanced_to_performance]
[PASSED] test_cli_profile_reflected[performance_to_balanced]  ...
```

That is the confirmation the earlier triage could only argue: the nine failures that run's predecessor had
(`cli.profile_reflected.*` and the GUI transitions) were the click-space/output mismatch, not the product, and
they disappear when the box has one output.  The 13 skips are the GUI graphics rows this applet does not draw
(`supports_graphics_switching()` is False on 26.04, so those items stay CLI-covered rather than claimed as
GUI-verified).

**The three that remain are the product, and this run states the finding more sharply than the previous ones
did.**  For each of `hybrid_to_integrated`, `nvidia_to_integrated` and `compute_to_integrated` the bundle holds:

```
[load_persisted_state] ... {'kind': 'graphics_transition', 'phase': 'rebooting',
                             'source': 'hybrid', 'target': 'integrated', 'current': 'integrated', ...}
verify: current='compute' target='integrated' match=False
```

So the switch to integrated is **accepted and read back as integrated before the reboot**, and the machine comes
up in **compute**.  It is not that the request is refused; it is that the choice does not survive the boot it
requires.  Fourth corroboration now (two installations, and this one with the two-output geometry variables
removed from the picture entirely), and the transitions that do not end in integrated all pass in the same run:
`integrated_to_hybrid` restores `current: 'hybrid'`, `integrated_to_nvidia` restores `current: 'nvidia'`.

Two refusals worth recording because both were right.  Arming this box immediately after the run answered
`Refusing: a pytest run is live on this machine` - the suite triggers its own **final cleanup reboot** after it
writes the report, so the teardown and my arming were about to race the same autologin and idle keys.  And on
24.04 the new busy-check refused twice over a marker that a **stale resume unit** had just stamped by replaying a
finished run; that one was a ghost, and the resume wrapper now refuses to replay a bundle with no `reboot-marker`
(see the entry above).  A guard that blocks real collisions and ghosts alike still has to be able to tell them
apart, which is what `reboot-marker`, the boot id and the recorded pid are for.

## `pytest tests/` on a lab box replayed 185 tests to itself, because the destructive gate defaulted on

I typed, on 10.17.90.120:

```
.venv/bin/python -m pytest tests/ -q
```

because the files under `tests/` read like unit tests. They are not only unit tests: the same tree holds
`test_brightness_preserved_across_reboot` and the switchable-graphics transitions.  So the invocation collected
reboot tests, and conftest's `pytest_collection_finish` did exactly what it is written to do for that case - arm
autologin and install a resume unit, storing `pytest_args=["tests/", "-q"]`.  When the box next booted, the journal
says:

```
17:12:37 systemd[1528]: Starting gui-testing-resume.service - Resume GUI testing pytest run after reboot...
17:12:38 sh[3784]:      === Resuming pytest run: .../artifacts/20261225T235412Z-df264b ===
```

and that replay ran **all 185 collected tests** - harness self-tests, both checklist suites, the GPU transitions,
the reboot tests - for about 40 minutes, unattended, while I was arming the box around it and believing it was
idle.  Its bundle reports `151 passed, 19 failed, 15 skipped, not_run: 0`, and my collector watched it grow from
21 items to 189.

**It is a bundle with no meaning for the checklists** - a mix of suites in an order no suite asks for, on a box
with no `pytest.sh` setup - and I am recording it as an incident, not as a result.  Two of the failures next to it
are also why its `19 failed` should not be read as product news: without `pytest.sh`'s privileged setup, most of
the destructive tests failed rather than succeeded (`test_brightness_preserved_across_reboot`,
`test_graphics_transition[integrated_to_hybrid]`, `[hybrid_to_compute]`).  Afterwards the box was on
`graphics: hybrid` with no run marker and no resume unit.  That is less damage than the episode sounds like, but
the safety came from the missing setup, which is luck, not design.

The design flaw is one character, and its comment contradicts it:

```python
# Avoid running destructive/state-changing tests by default on a dev box.
if os.environ.get("RUN_DESTRUCTIVE_TESTS", "1") != "1":
```

The default was **on**.  Now:

```python
if os.environ.get("RUN_DESTRUCTIVE_TESTS", "0") != "1":
```

with the skip reason naming `./pytest.sh` as the way to run them, because that entry point is what arms the
recovery unit, the resume budget and the busy-checks.  Nothing else changes: `pytest.sh` exports
`RUN_DESTRUCTIVE_TESTS=1` at line 43, and the resume wrapper already exports `1` (a resumed run is by definition a
`pytest.sh` run continuing).  `TestDestructiveTestsAreOptIn` pins the default, the entry point's opt-in, the resume
wrapper's opt-in and the wording of the skip reason.  While writing that test the hook's advisory name check caught
`RUN_DIR` being read without being bound - a `NameError` waiting on a path no run had taken yet - which is the same
check that has been catching this class of thing all week.

And a correction to something I said earlier today: I described that unit-test chain as harmless.  It wasn't - the
bundle it created became a resumable run, which is what made the ghost.  A harness self-test on a lab box is only
safe when it cannot arm reboot machinery, and now the default makes that the case rather than my judgement.

## 26.04's COSMIC Settings suite: 27 passed, 3 failed, 3 skipped - and all three failures were the harness's

`./pytest.sh cosmic-settings` on 26.04 at digest `376fef5a`, one enabled output, single driver: bundle
`20261226T015320Z-3112d8`, **27 passed, 3 failed, 3 skipped, `not_run: 0`** over 33 items.  That is the first time
this box has seen the 33-item collection rather than the 17-test one it was mapped against.

The three skips are what the arrangement predicts: both `test_display_rearrange` items (this box is deliberately
single-output for the power applet, so a drag of a display tile cannot be run - the multi-output coverage stays on
24.04, where it passed) and `test_re_committing_the_stored_name_changes_nothing`.

The three failures were each traced before any of them was called product news, and none is product news:

**Two time-format items were decided by an unreadable strip.**  The assertion reads

```
AssertionError: before-state was not a 12-hour panel clock: 'I ea ae eee'
```

and the reading that produced it is `{'output': 'HDMI-A-1', 'box': [0, 0, 2560, 40], 'height': 40,
'scale': 1.0, 'text': 'I ea ae eee', 'characters': 11}`.  I fetched the crop that reading was made from
(`items/time.twenty_four_hour_everywhere/verify/014-top-band-strip.png`), upscaled it 3x and looked at it: it
draws `Workspaces  Applications   Dec 25, 7:58 PM`.  Then I tried to make tesseract produce that answer - up-scales
3, 4, 6 and 8; psm 6, 7 and 11; normal and inverted; sliding 320/480/640 px windows; autocontrast; a hard
threshold at the 2nd percentile from the top.  Every answer was `- = ~` noise.  The panel is a 40 px strip on a
scale-100 % output, so its text is about 13 px, and that is where this OCR stops working: the same UI on the
scale-2 output of the other box reads cleanly.  So the harness reported on text it had never read.

Three fixes, in the order they matter:

* `pick_band_reading()` ranks readings by whether they contain a **clock-shaped token**, and only then by length.
  The old rule was "most characters wins", and here the noise (11 characters) is what won.
* Every band read now carries `plausible_clock`, and the two items **skip** naming a reading gap when it is false
  - including after the pointer nudge, which was the last thing standing between the readings and `pytest.fail`.
  A claim about drawn text needs a reading of drawn text.
* `locate.transcribe_with_model()` asks the model that already picks marked candidates to **transcribe** the band
  (the crop at 3x), requested only by the items whose verdict is the text, because a call costs tens of seconds.
  `answer_segment` gained a `marker` argument so a `TEXT:` reply parses, with its old `PICK:` default pinned.

**The amplification failure was an assertion about a key rather than about a switch.**  Its line is

```
[sound] 'Amplification': clicked at [1167, 512] on the line [];
        keys com.system76.CosmicAudio/v1/amplification_sink=None -> 'false' ...
AssertionError: the sink switch's key read None then 'false': ... did not change value
```

An absent key and `'false'` are the same **effective** state, so the click did not actuate the control - which is
a locator gap ("where the switch actually is on this row"), not a broken switch, and the run's own other item
proves the control works on this box: `test_amplification_raises_the_output_row_and_the_server_agree` passed with
`ceiling with amplification off: row 100, sink 100%; with it on: row 150, sink 150%`.  `_moved()` now compares
effective state, `_key_writes()` records the write separately, and the item skips with the difference spelled out
("the row answered by writing the value it already had") instead of failing.

One open measurement from this item, recorded rather than resolved: the first click went `absent -> 'false'`, the
next run's went `'false' -> 'true'`.  Both are consistent with the switch having been **on** while its key was
absent, which would mean `absent` is not "off" on this release, and `_restore_switches` would be restoring to a
state the box did not start in.  The next measurement is the audio server's own ceiling (the sibling item's
witness) read with the key absent, `'false'` and `'true'`, which decides the default instead of assuming it.

## 24.04's six skips were the output the window happened to open on

The rerun of the 33 items at digest `376fef5a` (bundle `20261226T015444Z-ad7887`) reported **25 passed, 2 failed,
6 skipped** where two hours earlier the same box and arrangement gave **31 passed, 2 skipped, 0 failed**
(bundle `20261225T215842Z-a86baa`).  The skip reasons were locator gaps of several kinds at once - the sidebar
label `System & accounts` unreadable, the Device-name caret never established ("best 20052 px, needs 250"), two
display-tile aims never proven, a volume drag "rejected before input", no clock preview on Date & time - which is
the shape of a global change, not of six unrelated regressions.

The session fixture's own record has it:

```
20261225T215842Z-a86baa   window [431, 161, 1059, 798]   -> eDP-1   (0,0, scale 2)
20261226T015444Z-ad7887   window [2353, 131, 1057, 797]  -> HDMI-A-1 (1920,0, scale 1)
```

Same release, same arrangement, and COSMIC opened the settings window on a different output.  Both halves of the
harness then degrade for reasons already measured on this page: the text is at the small-text floor the panel band
demonstrated, and `_click_frame` can only aim at a point on the output the compositor normalises `mouseto`
against, so aims are refused before any input is sent.  Note that the six items **skipped** rather than failed,
which is the rule working: those are tooling gaps reported as tooling gaps.

The lever available is to ask again: `open_settings()` now measures which output the window landed on, re-opens it
up to three times if that is not the output whose text is drawn largest, records every attempt in the `window`
detection, and appends the shortfall to the session summary - which `tests/cosmic-settings/conftest.py` prints as
a warning, so a later skip sits next to its cause in the log.  A single-output box is unaffected.  Whether the
window lands where asked, and whether the six skips return, is a measurement the focused run on that box is
making; it is not claimed here.

## A bare `pytest` on a lab box can no longer arm reboot machinery - shown, not assumed

After the `RUN_DESTRUCTIVE_TESTS` default was fixed, the new band self-tests were run on 26.04 as

```
.venv/bin/python -m pytest tests/test_band_reading.py -q
```

and afterwards: no new bundle, `NO-MARKER`, no `gui-testing-resume` unit.  That is the mechanism of the ghost run
gone at the root - a bare invocation collects no runnable reboot tests, so conftest's
`pytest_collection_finish` returns before stamping a marker or installing a unit.  (Writing those tests, the same
box caught a bug in them: `from harness.gui import locate` binds the **function** the package re-exports, not the
module whose global the test was patching, so three of eleven failed with `AttributeError` until the module was
taken with `importlib.import_module`.)

## The four items that failed on 26.04, re-run: 4 passed - and the retry question the band reading raised

Deployed to 26.04 at digest `cf9b601f` and asked for exactly the items that had been red or suspect:

```
./pytest.sh cosmic-settings -k "top_panel_clock or seconds_appear_in_the_top_panel or amplification"
```

Bundle `20261226T052609Z-3978a9`: **4 passed, 0 failed, 0 skipped** -

```
[PASSED] test_sound_amplification.py::test_the_amplification_switch_changes_its_stored_state
[PASSED] test_sound_amplification.py::test_amplification_raises_the_output_row_and_the_server_agree
[PASSED] test_time_format.py::test_the_top_panel_clock_follows_the_toggle
[PASSED] test_time_format.py::test_seconds_appear_in_the_top_panel
```

so the amplification fix (effective state, not a stored key) and the band fixes both hold on the box that
contradicted them.  The two time items' own evidence is the part worth reading:

```
verify/004-top-band.json   'Workspaces Applications Dec 25, 10:30PM'   plausible_clock True   band 40 px
verify/001-top-band.json   'Workspaces Applications Dec 25, 22:30'     plausible_clock True   band 40 px
verify/002-top-band.json   'Workspaces Applications Dec 25, 10:31PM'   plausible_clock True   band 40 px
```

That is the before-state, the 24-hour after-state (`22:30`, so the toggle reached the panel), and the
seconds-era panel.  Each record also keeps its losing readings next to the winner - the 56 px and 72 px crops
that OCR'd to `| = | Dec 25, 10:30PM | 7 | | uy « @ @ 6 7 ®` - which is what makes "the winner was chosen, not
invented" checkable.

**The question this raises is how reliable this OCR is on that strip, and the answer is "less than the earlier
write-up assumed".**  Same output, same 40 px band, two bundles:

| bundle | reading of the same strip | characters |
|---|---|---|
| `20261226T052609Z-3978a9` | `Workspaces Applications Dec 25, 10:30PM` | 52, clock-shaped |
| `20261226T015320Z-3112d8` | `I ea ae eee` | 11, no clock |

So the failure mode is **bimodal, not absent**: tesseract sometimes reads this 13 px text and sometimes returns
noise, and nothing in the harness distinguished the two cases.  `panel_band` now takes its crop set **a second
time** when the first pass found no clock-shaped token, and only then pays for the model call - two seconds
before tens of seconds.  Six self-tests pin the order (`capture → re-capture → model`, and the two cases that
must not spend a model call at all).

## A focused run reported itself as a truncated one, which made `not_run` useless

That bundle also said:

```
passed: 4     not_run: 29     total: 33     Run status: unknown
```

The 29 were not un-run work; the command line's own `-k` had excluded them.  The cause is a hook order:
`_gui_collected_nodeids` is filled in `pytest_collection_modifyitems`, and pytest's deselection happens in its
own hookwrapper, after it.  That matters because `not_run` is the truncation signal - the thing that says "a boot
never came back and the switchable-graphics ladder stopped half way" - and `_derive_status` reads it as
non-passing.  Conflating a deliberate subset with a hole makes the one number that matters unreadable in exactly
the runs someone looks at closely, and it dragged a clean 4/4 run to `unknown`.

`pytest_collection_finish` now records `session.items` as the selection and the removals as `pytest_deselected`;
the report prints `deselected: N` plus a line saying those are not counted as not_run.  Pinned from both sides in
`tests/test_run_report.py`: the focused run explains itself, a truncated run still lists `[NOT RUN]` and stays
`unknown`, and a whole-suite run gains no new line.

## 24.04 with the band fix: both panel-clock items green, and the window-placement lever measured dead

Deployed to 24.04 at digest `4f88844e` and asked for the modules that had been red or skipped there:

```
./pytest.sh cosmic-settings/test_time_format.py cosmic-settings/test_system_hostname.py \
            cosmic-settings/test_display_rearrange.py
```

Bundle `20261226T053021Z-9d8523`: **7 passed, 4 skipped, 0 failed, `not_run: 0`, `Run status: passed`** - and all
six `test_time_format` items passed, including `test_the_top_panel_clock_follows_the_toggle` and
`test_seconds_appear_in_the_top_panel`, both of which were **failing** at the previous digest.  So the band fix
(plausibility before length, re-capture, model on request) holds on the second box and on the scale-2 panel, not
only on the 26.04 strip it was designed against.

The four skips that remain are consequences of the window's output, and the report says so in its `Skipped:`
section - which is worth knowing before going hunting in a log, because the reasons are in the bundle:

```
test_typing_through_the_rows_edit_affordance_reaches_the_system
  no point along the 'Device name' row put the caret in an entry: typing never repainted the
  row (best 15636 px, needs 250). Candidates: [('x=3405,y=306', 0, False), ('x=3380,y=296', 15636, False), …
test_dragging_a_display_tile_rearranges_the_displays
  every aim was rejected before input: no delivered drag (rounds [{'aim': None, 'source': None}, …])
```

Every candidate x in the first message (3290-3405) is inside HDMI-A-1, which is where the window was.

**The re-launch lever did not work, and the run measured that rather than leaving it implied:**

```
placement: wanted eDP-1 (scale 2), landed HDMI-A-1, launches 3
  launch 1  [2353, 131, 1057, 797]  HDMI-A-1   197240 px changed
  launch 2  [2353, 131, 1057, 797]  HDMI-A-1   197262 px changed
  launch 3  [2353, 131, 1057, 797]  HDMI-A-1   197401 px changed
```

Same box to the pixel three times: **COSMIC restores the placement of an app it has opened before**, so closing
and re-opening cannot move the window - that box is a memory, not a roll.  Two consequences, both applied:

* the loop now stops at the **second identical box** (`compositor_restored_it: true` in the placement record)
  instead of spending a third launch and ~20 s producing a third copy of one number;
* the sentence "re-opening cannot move it" goes into the log at the point where the attempt stops, so the next
  reader does not re-try the lever that this run disproved.

What might actually move it is a different lever, and `probes/window_placement.py` looks for it - what a
launch/close cycle writes under `~/.config/cosmic` and `~/.local/state/cosmic`, whether perturbing one of those
values moves the measured box, and whether the pointer's output decides it.  Every phase answers with the window
box and nothing else.  What it finds is recorded when it lands; nothing here is claimed on its behalf.

One thing that **did** change without any lever being pulled: the six skips of `20261226T015444Z-ad7887` are down
to four with the window still on HDMI-A-1.  The two panel-clock items that had failed and the two that had been
among the six are now green, because they no longer depend on reading small text - the band reader works on either
output and picks the plausible reading.  That is the pattern this whole page keeps confirming: what looked like
"the window is on the wrong output, therefore six items are untestable" was mostly "the reader is not good enough
at small text, therefore four of those six items were untestable".

## Two ways my own reading of a result was wrong, both about exit codes

**A pipe swallowed an arm failure.**  A 24.04 arming step ran as

```
bash scripts/arm_gui_session.sh 2>&1 | tail -3
echo "arm rc=$?"
```

and printed `arm rc=0` next to `not armed: --setup-only failed`.  `$?` there is `tail`'s status, not the
script's: the pipeline's last command.  `arm_gui_session.sh` does exit 1 on that path - the code was right, my
reading of it was not.  The cause of the failure was mine too: the sudo passphrase is read from stdin and I had
dropped the `printf '%s\n' system76 |` that feeds it, so the privileged setup never ran and the box stayed at
`cosmic-greeter`.  Consequence worth noticing: the following probe then measured a desktop that did not exist.
Collectors now ask the **remote** shell for the status (`bash script > log 2>&1; echo "rc=$?"` inside the ssh
command), which is the only place the real one is available.

**A probe called "no compositor" a finding about the desktop.**  With the session down, `cosmic-randr` returns
nothing and `window_placement.py` printed

```
layout: []
VERDICT single output: there is no output choice for a window to get wrong
```

which is a sentence about the arrangement, derived from no measurement at all.  That is the same mistake this
harness exists to prevent, one layer up.  An empty layout is now its own verdict - *no compositor session to
ask* - with exit 2, distinct from `single output`, which is a real arrangement measured through one enabled
connector.

## The compositor does have a "put this window on that output" verb, and the first probe run that found it mis-measured it

`probes/window_placement.py` on 24.04 (probe run `20261226T061428Z-a7e019`) re-read the shipped shortcut file
rather than trusting the harness's own table of chords, and that is where the lever is:

```
(modifiers: [Super, Alt],        key: "Left"/"Down"/"Up"/"Right"): SwitchOutput(dir)
(modifiers: [Super, Shift, Alt], key: "Left"/"Down"/"Up"/"Right"): MoveToOutput(dir)
(modifiers: [Super, Shift],      key: "j"/"k"/"l"):               Move(Down/Up/Right)
(modifiers: [Super],             key: "x"):                       SwapWindow
```

`MoveToOutput` is the one that moves the **window**, and it is the only cross-output lever this harness has:
`drag()` requires both endpoints on one reachable output, because a `mouseto` pair is interpreted against a single
output - the same rule the 695 px miss taught.  So "drag the title bar over to the other panel" is not expressible
here at all, and the panel applet's help text (`Move window  Shift + Super + arrows`) describes `Move(...)`,
which is not it.

**The probe's own answer from that run is discarded, and it is worth being blunt about why.**  It printed

```
window [985, 10, 17, 13] on eDP-1; wanted eDP-1
VERDICT phase E: reached eDP-1=True
```

A `17 x 13` region at `[985, 10]` is the panel's clock digits: the launch had produced no window, and a diff
against a frame with no window in it always finds *something*.  The verdict was also a tautology - with the
session properly armed, the settings window opened on eDP-1 by itself, so "reached eDP-1" was true before any
press.  Two failures of the same rule, in the harness that exists to enforce it.

Both are closed:

* `measure_window()` refuses any changed region under `MIN_WINDOW_AREA_PX` (100 000 px; the settings window
  measures about `1057 x 797`, ≈841 k px) and reports the region it turned down, so the reader sees the offender;
* phase E now moves the window **away** to the other output and then back, so the chord is exercised in a
  direction where being wrong is detectable, and both legs go through the workflow's
  `move_window_to_output` - one implementation of the measurement, not two.

The chord is wired into `open_settings`: when the window lands on an output this harness reads badly, it presses
`MoveToOutput` **once**, re-measures the box, and repeats only if that press moved something; two presses that
change nothing stop it, because a chord that does not move a window once will not move it six times.  Every press
is recorded in `placement.move` with the box that followed it, and the session summary says which output the
window ended on and how it got there.  Eight pins in `tests/test_display_randr.py` cover the direction chooser
(Left for `[2353, 131, 1057, 797]`, Right for `[431, 161, 1059, 798]` - the two boxes this page has actually
measured - Down for a vertical arrangement), the chord map being Super+Shift+Alt and not Super+Alt (which is
`SwitchOutput`, i.e. focus), the 17x13 rejection, and the "stops when it is not moving" rule.

## 24.04's six skips are gone, and the record shows which output did it

Re-running exactly the modules that had skipped, at digest `dbb04607` (bundle `20261226T061954Z-cd9854`):

```
passed: 5     not_run: 0     total: 5     Run status: passed
[PASSED] test_system_hostname.py::test_typing_through_the_rows_edit_affordance_reaches_the_system
[PASSED] test_system_hostname.py::test_re_committing_the_stored_name_changes_nothing
[PASSED] test_system_hostname.py::test_the_about_page_still_reports_the_hardware_it_did
[PASSED] test_display_rearrange.py::test_dragging_a_display_tile_rearranges_the_displays
[PASSED] test_display_rearrange.py::test_dragging_a_tile_without_leaving_its_column_changes_nothing
```

The `Skipped:` section of that report is empty, which is the whole claim.  The session's own placement record is
the reason, and it is in the bundle (`items/cosmic_settings.session/setup/002-window.json`):

```
window [431, 161, 1059, 798] on eDP-1
wanted eDP-1  landed eDP-1  launches 1  restored False  moved_by_chord False
```

**One launch, on the scale-2 output.**  So the difference between this run and `20261226T015444Z-ad7887` (window
`[2353, 131, 1057, 797]` on HDMI-A-1, six skips) is which output the compositor had the window on - and the thing
that changed that was not a harness lever at all: the box went through a full arm (setup + graceful reboot +
autologin), and a fresh session put the window back on eDP-1.  The remembered HDMI placement was session state,
not a permanent property of the box.

Two things this does **not** claim:

* it does not prove the `MoveToOutput` chord works - `moved_by_chord` is false here because the chord was never
  needed.  That lever is still unexercised, and phase E of the probe (move away, then back) is the run that will
  exercise it;
* it does not mean placement can be relied on.  It has now flipped on the same box twice, so the harness keeps
  measuring which output the window is on, records it in every bundle, and warns when it is not the one whose text
  is legible - because a skip with that line next to it is diagnosable, and a skip without it is a hunt.

## A self-test of mine failed, and the code was right

The new placement tests ran on 24.04 and one failed:

```
FAILED ...::test_a_disabled_output_is_never_the_one_asked_for
assert (None is not None)
```

`_readable_output` returned `None` because disabling eDP-1 on that arrangement leaves **one** enabled output, and
`len(live) < 2` deliberately means "nothing to enforce".  My assertion wanted a preference where none exists;
returning the lone output's name would put `open_settings` into a re-launch loop on a box with no choice to make -
the very cost the single-output case exists to avoid.  Fixed by splitting the claim I had fused in one test: one
enabled output is no preference, and a disabled scale-2 connector cannot win a tie between two live panels.

## A run that never started, and the collector that reported someone else's result

26.04's full 33-item COSMIC run did not happen.  The harness said so plainly:

```
GUI preflight: clicking the desktop's open coordinate and looking for a menu...
wayland: none (no wayland-N socket in /run/user/1000)
FAIL: could not determine the display geometry: cosmic-randr, xrandr and GDK all failed (…)
Refusing to start: the desktop did not respond to the harness.
  Unlock the session (or fix injection), then start again; or set GUI_TESTING_SKIP_GUI_PREFLIGHT=1 …
pytest.sh rc=1
```

and it created **no bundle**.  That is the guard doing its job: with no compositor, clicking would produce
failures that look like the desktop's, so the run is refused instead.

The cause was mine, and I made it twice in one day: `arm_gui_session.sh` step 1 reads the sudo passphrase from
stdin, and I invoked it without `printf '%s\n' system76 |` on the pipe.  So the box stayed at
`cosmic-greeter`, `cosmic-randr` answered `Error: WaylandConnection(NoCompositor)`, and `pytest.sh` refused.

What bothers me more is what happened after the refusal.  My collector defined "the result" as

```
ls -1dt ~/gui-testing/artifacts/*/ | head -1
```

so it printed the **previous** bundle's report - `passed: 4, not_run: 29, Run status: unknown` from
`20261226T052609Z-3978a9` - as though it were the verdict of a run that had never started.  A missing result was
rendered as a borrowed one, and the borrowed numbers happened to be plausible.

Both halves are now closed:

* **the run announces its own directory.**  `_ensure_run` prints `GUI testing: RUN_DIR=<path>` (flushed) into the
  log, so "which bundle did this run make" is a grep rather than a guess, and "none" is a distinguishable
  outcome.  Pinned in `tests/test_run_report.py`, including the flush - an announcement sitting in a buffer is
  not one.
* **the arm failure names its own cause at the point of failure**: the passphrase goes on stdin, over a plain
  `ssh` and never `-t`, and the cascade that follows when it is missing (greeter → `NoCompositor` → refused
  run).  The requirement was already documented - in the script's header comment - which is precisely why
  reading a header comment is not the same as having the failing step tell you.

Worth keeping the good part of this: three separate guards worked on that day - the GUI preflight refused a
sessionless run, `pytest.sh`'s busy-check refused to race a live suite, and a bare `pytest` armed nothing.  The
errors that cost time today were all in the layer I write by hand in a shell.

## 26.04's full COSMIC suite: 29 passed / 4 skipped / 0 failed — and the skip that was my aim, not the desktop's

Bundle `20261226T064413Z-d3e102` (digest `4f83a564`, one enabled output: HDMI-A-1 2560x1440 @0,0 scale 1):

```
passed: 29   skipped: 4   not_run: 0   total: 33   Run status: passed
```

The four time-format items and both amplification items that had failed at the previous digest are green, and the
session's placement record reads `[752, 196, 1053, 793] on HDMI-A-1, launches 1`.  The four skips are two
`test_display_rearrange` halves (`item 17 needs a second display plugged in; this box reports {'HDMI-A-1': (0, 0)}`
— expected on a deliberately single-output box, and that coverage passes on 24.04) and both `Device name` edit
items.

**Those two were my aim, and the evidence for that was archived by the item itself.**  I fetched the annotated
set-of-mark sheet the item had saved and looked at it: the edit pencil is plainly drawn.  Lining the numbers up:

```
band searched     [1723, 343, 82, 36]
pencil ink        x 1701-1731, y 327-357
all nine aims     y = 361,  x = 1749-1819
```

The band started **22 px right of the icon's left edge** and 16 px below its top, and every aim was 4-34 px below
the ink.  Two independent causes:

* the band's left edge came from the value word's box (`value right + 8` = 1723) and on this arrangement that box
  reaches **past** the icon, so the band began inside it.  The segmentation had nothing to offer — round 0
  recorded `candidates: []` — so the run fell back to points 24-120 px in from the row's right edge, all of them to
  the right of the pencil;
* every aim used the text line's mid-y (361), while the icon's ink sits **above** the text line.

What made the skip look like a product problem was my wording, not the data: the reason read `typing never repainted
the row (best 21319 px, needs 250)`, a sentence contradicting its own numbers.  Those candidates *did* repaint the
row band eighty times over the floor; what rejected them was the page guard, because the page changed under the
keystrokes — the search field, exactly the failure this row is known for.  `edit_row` now reports the two outcomes
apart, naming the guard that vanished.

The fixes, in order of how much they buy:

1. `_affordance_band`: left edge is `min(value right + 8, right edge - AFFORDANCE_REACH_PX)` with the reach
   measured on both arrangements (74-104 px on 26.04 at 2560x1440, 170-225 px on 24.04 at scale 2), and one icon
   height above and below the text.  For this row that is `[1545, 320, 260, 54]` — the icon is inside it on both
   axes.
2. `_ink_runs` reports the vertical centre of its **own ink** (`top`/`bottom`/`y`), because the model's marks were
   close but low: it answered `red (1703, 369)` and `green (1780, 365)` for an icon at y 327-357 — x right, y
   12-38 px low, which is as precise as a mark on a scaled sheet can be.  Pixels get the last word.
3. `snap_point` moves any aim that lands near ink onto that ink's centre, and every attempt records `proposed_as`
   and `snapped_to_ink`, so the bundle holds both numbers instead of only the click.

Also from that bundle: the panel-band retry was asking the **dock** for a clock, six times
(`no clock in any bottom band read (['ony es it'])`).  The bimodality that motivated the retry is a property of the
panel; the dock draws icons and its items are verified in pixels.  One criterion now serves both the re-capture and
the model fallback (`_band_needs_another_look(readings, edge=…)`), so they cannot disagree about whether to pay.

Ten pins in `tests/test_row_affordance.py` restate the old band as a non-overlap assertion, pin the measured row
against the pencil's box, pin the value-word mistake directly, and show that a band starting below the icon finds no
icon — the detector was never the problem, its window was.

## 24.04's full 33-item suite at the current digest: 31 / 1 / 1, and placement is no longer a variable there

Bundle `20261226T063438Z-eaa5ff` (digest `93b92bc`):

```
passed: 31   failed: 1   skipped: 1   not_run: 0   Run status: failed
```

The placement record is the good news and it is unambiguous — **all 33 settings sessions** in that run read:

```
window [431, 161, 1059, 798] on eDP-1 | wanted eDP-1 | launches 1 | restored False | moved_by_chord False
```

One launch on the scale-2 output, every time, in a suite that opens and closes the app dozens of times.  The
remembered HDMI-A-1 placement that cost six items in `20261226T015444Z-ad7887` is gone after a fresh arm, and
`MoveToOutput` was never needed (`moved_by_chord` false throughout) — which is why that lever remains unexercised
rather than proven.

### The failure was my pattern, and its own message disproved it

```
com.system76.CosmicAppletTime/v1/show_seconds reads true, the page is showing a clock, and that clock has no
seconds field: '… December 26, 2026 1:12:;04AM at Date & time …'
```

`1:12:;04AM` is a clock **with** seconds: `1:12`, a colon, a `;` misread for a digit, `04`.  `CLOCK_SECONDS`
required `HH:MM:SS`, so the run reported a product fault for this harness's reading.  Note what was *right* in
that run — the key was toggled and witnessed, the pane was closed, the clock was read — so the only wrong part was
the regex.

`_seconds_in(text)` replaces it and answers three ways, because the two halves of item 33 must not disagree about
what a seconds field is:

| `seen` | when | what the item may do |
| --- | --- | --- |
| `True` | read exactly, or through **punctuation only** (`[^\w\s]{1,3}` between minutes and seconds) | pass, and say which |
| `False` | the clock reads **cleanly** and has no seconds | fail the product, quoting that clean clock |
| `None` | no well-formed clock in the read | re-read once, then skip |

The tolerance is punctuation-only on purpose: a clock without seconds separates its time from everything else with
whitespace, so `1:12 AM`, `22:30`, `1:12, 2026` and `10:30: the time` cannot be crossed into a false seconds
reading.  Eight pins, every string quoted from a lab box.

### The skip stayed, and it is the right kind of skip

```
Skipped: test_a_volume_drag_does_not_reset_the_balance
  the volume drag did not land (target 94, channels {'front-left': 49, 'front-right': 41}) - the row's own verdict
  belongs to test_sound_volume.py, and with no volume move there is nothing here that could have reset anything
```

That is a slider locator gap on this box, reported as one, with the numbers the aim produced.  The balance item does
not pretend to have moved volume and does not blame the sound stack.
