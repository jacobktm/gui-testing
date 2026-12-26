"""Checklist items 32 and 33: the time-format toggles.

    32  Toggling 24-hour time takes effect in Settings preview, on top panel, and on the lock screen.
    33  Toggling seconds takes effect in Settings preview and on top panel.

Labels and keys are measured on 10.17.90.120 (24.04, 2026-12-22), one level below the sidebar: Time &
language is a card list and the toggles live on **Date & time**, which reads `Date & time December 22,
2026 11:24AM ... Time zone America/Denver ... 24-hour time ... First day of week Sunday ... Date &
time applet`.  The toggle writes one key, `com.system76.CosmicAppletTime/v1/military_time`, and the
Settings preview follows it in the same capture: `December 22, 2026 11:47AM` becomes
`December 22, 2026 11:47`.

The **top-panel half did not follow** on the box as it stood in December, and this file records the
measurement rather than hiding it: with the key written and the preview already showing `11:47`, the
panel band still read `Dec 22, 11:47AM` at 0 s, 6 s and 15 s after the click, and after a pointer nudge.
The panel assertions therefore sit in their own test, with the elapsed times in the failure message, so
a green preview cannot mask a red panel and one run cannot blame the wrong half.  **It did not reproduce
on a freshly installed box**: run `20261224T185125Z-158626` on a 24.04 install made the same day read
`Dec 24, 11:52AM` before the toggle and `Dec 24, 11:52` two seconds after it, with
`cosmic-panel 1.12.0~1797539714~24.04~52b13c3`.  The rebuild changed the box's accumulated config *and*
its packages at the same time, so which of the two mattered is not recoverable from what is left.

Item 33's control is **not on the Date & time page**, which is why an earlier attempt at it skipped:
it is inside **Date & time applet**, one level deeper.  Measured 2026-12-24 (probe run
`20261224T210754Z-13d40d`): that sub-page's own column reads `Date` (y 290), `Day of week` (y 339) and
**`Seconds`** (x 1142 y 387, conf 96.6) - a row no earlier run had opened.

The **lock-screen half of item 32** is not witnessed: a locked session breaks every other capture in
the run, and no measured lock-screen capture exists yet.  It is recorded as
`lock_screen_half.witnessed: false` instead of being left out of the coverage document.
"""
from __future__ import annotations

import re
import time

import pytest

from harness.cosmic.state import (CONFIG_ROOT, STATE_ROOT, read_config_value, run_witness)
from harness.dotool import key

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

TWENTY_FOUR = "time.twenty_four_hour_everywhere"
SECONDS = "time.seconds_in_preview_and_panel"
MILITARY_KEY = "com.system76.CosmicAppletTime/v1/military_time"
CLOCK_12 = re.compile(r"\b\d{1,2}:\d{2}\s*(AM|PM)\b", re.IGNORECASE)
CLOCK_24 = re.compile(r"\b([01]?\d|2[0-3]):\d{2}\b")
#: how long to give the panel before calling it stale.  15 s was measured; the applet repaints on the
#: minute at worst, so this covers a tick plus slack.
PANEL_GRACE_SECONDS = (2, 20, 45)
#: The one machine where this item is known to pass is the user's own workstation - also Pop!_OS 24.04 -
#: reported on 2026-12-23: "toggling 24 hour time on this machine works as expected".  Its versions were read
#: statically from /var/lib/dpkg/status (nothing is run on that machine), and they are **older builds of the
#: same release** than the lab box's: panel 1795553130~7e3dc12 and settings 1795559883~33991c1, against the
#: box's 1796686839~5e11c96 and 1796414287~5a98461.  So this is a regression inside 24.04, not a difference
#: between releases, and the build window is the useful part of the finding.
GOOD_ON = ("cosmic-panel 1.12.0~1795553130~24.04~7e3dc12",
           "cosmic-settings 1.12.0~1795559883~24.04~33991c1")
#: which release drew the panel, recorded with any verdict about it
VERSION_QUERY = ("dpkg-query -W -f='${binary:Package} ${Version}\n' cosmic-settings cosmic-panel "
                 "cosmic-panel-applet 2>/dev/null | tr '\n' ' '")


@pytest.fixture
def clock_page(settings):
    """Time & language -> Date & time, or a skip naming the hop that failed."""
    nav = settings.go_to_page("time", item_id=TWENTY_FOUR)
    if not nav.success:
        pytest.skip(f"Time & language unreachable: {nav.summary}")
    sub = settings.open_subpage("Date & time", item_id=TWENTY_FOUR)
    if not sub.success:
        pytest.skip(f"Date & time sub-page did not open: {sub.summary}")
    return sub


def _normalize_to_twelve(settings, reason: str) -> None:
    """Put the box back on 12-hour before asserting a before-state.

    A previous test may have failed between the toggle and its revert - which happened on the first
    run of this file - and then the before-state assertion reads a box that is already 24-hour and
    fails for the wrong reason.
    """
    preview = settings.content_words(item_id=TWENTY_FOUR).get("text", "")
    if CLOCK_12.search(preview):
        return
    print(f"[cosmic] normalizing the clock to 12-hour ({reason})", flush=True)
    settings.act("24-hour time", item_id=f"{TWENTY_FOUR}.normalize",
                 config_roots=(CONFIG_ROOT, STATE_ROOT))


def _panel_band(settings, *, item_id: str, stage: str) -> dict:
    """One reading of the top panel, or a skip when nothing in it could be read.

    Both halves of item 32 compare what the panel **says** against what the config says, so an illegible
    reading has to stop the item rather than decide it.  Measured on 26.04 (bundle
    `20261226T015320Z-3112d8`): the before-state assertion failed over the string `'I ea ae eee'`, while the
    crop that reading was made from - archived in that bundle, viewed afterwards - plainly draws
    `Dec 25, 7:58 PM`.  The harness reads the band with OCR, then with the model; when neither finds a
    clock-shaped token the honest result is "this harness cannot read this panel", which is a reading gap.
    """
    band = settings.panel_band(item_id=item_id, evidence=True, model_fallback=True)
    if not band.get("plausible_clock"):
        pytest.skip(
            f"the {stage} reading of the top panel was not legible: "
            f"{[entry.get('text') for entry in band.get('readings', [])]} holds no clock-shaped token and the "
            f"model read nothing either.  A panel this harness cannot read cannot judge what the panel draws; "
            f"the strip crops and the model's sheet are in this bundle under {item_id}.")
    return band


def test_the_preview_follows_the_toggle_and_writes_one_key(settings, clock_page):
    """The Settings-preview half of item 32, plus the key that stores it."""
    _normalize_to_twelve(settings, "before the preview assertions")
    before_preview = settings.content_words(item_id=TWENTY_FOUR)
    assert CLOCK_12.search(before_preview.get("text", "")), (
        f"before-state was not a 12-hour preview: {before_preview.get('text', '')[:200]!r}")

    toggled = False
    try:
        result = settings.act("24-hour time", item_id=TWENTY_FOUR,
                              config_roots=(CONFIG_ROOT, STATE_ROOT))
        toggled = result.success
        assert result.success, (
            f"{result.summary}; hover_only={result.data.get('hover_only')}, "
            f"diff={result.data.get('config_diff')}")

        keys = [key for diff in result.data["config_diff"].values()
                for key in diff["appeared"] + diff["changed"]]
        assert MILITARY_KEY in keys, (
            f"the toggle wrote no time-applet key; touched {keys}")

        after_preview = settings.content_words(item_id=TWENTY_FOUR)
        preview_text = after_preview.get("text", "")
        assert not CLOCK_12.search(preview_text), (
            f"the Settings preview still reads 12-hour: {preview_text[:200]!r}")
        assert CLOCK_24.search(preview_text), (
            f"the preview shows no clock at all after the toggle: {preview_text[:200]!r}")

        stored = read_config_value(CONFIG_ROOT, MILITARY_KEY)
        assert stored is not None and "true" in stored.lower(), (
            f"{MILITARY_KEY} reads {stored!r} after enabling 24-hour time")
        result.data["preview_before"] = before_preview.get("text", "")[:120]
        result.data["preview_after"] = preview_text[:120]
        result.data["lock_screen_half"] = {
            "witnessed": False,
            "note": "no measured lock-screen capture yet; locking the session breaks every other "
                    "capture in the run",
        }
    finally:
        if toggled:
            back = settings.act("24-hour time", item_id=f"{TWENTY_FOUR}.revert",
                                config_roots=(CONFIG_ROOT, STATE_ROOT))
            if not CLOCK_12.search(settings.content_words(item_id=TWENTY_FOUR).get("text", "")):
                print(f"[cosmic] WARNING: could not restore the 12-hour preview: "
                      f"{back.summary}", flush=True)


def test_the_top_panel_clock_follows_the_toggle(settings, clock_page):
    """The top-panel half of item 32, measured at three elapsed times, plus one after a pointer nudge.

    Kept separate from the preview test on purpose: on 24.04 the preview followed and the panel did
    not, and a single test would have reported that as "24-hour time is broken" instead of naming the
    half that is broken.
    """
    _normalize_to_twelve(settings, "before the panel assertions")
    before_panel = _panel_band(settings, item_id=TWENTY_FOUR, stage="before-state")
    assert CLOCK_12.search(before_panel.get("text") or ""), (
        f"before-state was not a 12-hour panel clock: {before_panel.get('text')!r}")

    toggled = False
    readings: list[dict] = []
    try:
        result = settings.act("24-hour time", item_id=TWENTY_FOUR,
                              config_roots=(CONFIG_ROOT, STATE_ROOT))
        toggled = result.success
        assert result.success, result.summary
        assert MILITARY_KEY in [key for diff in result.data["config_diff"].values()
                               for key in diff["appeared"] + diff["changed"]], (
            f"the toggle did not write {MILITARY_KEY}: {result.data['config_diff']}")

        elapsed = 0
        for wait in PANEL_GRACE_SECONDS:
            time.sleep(wait - elapsed)
            elapsed = wait
            band = settings.panel_band(item_id=f"{TWENTY_FOUR}.panel+{wait}", evidence=True, model_fallback=True)
            readings.append({"after_seconds": wait, "text": band.get("text"),
                             "output": band.get("output"), "box": band.get("box"),
                             "height": band.get("height"),
                             "how": band.get("how"), "plausible": bool(band.get("plausible_clock"))})
            if band.get("plausible_clock") and not CLOCK_12.search(band.get("text") or ""):
                result.data["panel_readings"] = readings
                return

        # Is the strip not *updated*, or not *redrawn*?  Those are different bugs, and the user's other
        # report - COSMIC controls that only draw after the pointer moves - predicts the second one.  One
        # extra reading settles it: nudge the pointer a few pixels on the desktop just below the clock, then
        # read the strip again.  A move cannot dirty the comparison (the cursor sprite never appears in a
        # capture, measured), and if the clock was only lacking damage, it turns 24-hour right here.
        box = readings[-1].get("box") or [0, 0, 0, 0]
        nudge = settings.nudge_pointer(box[0] + box[2] // 2, box[1] + box[3] + 30)
        time.sleep(1.0)
        nudged = settings.panel_band(item_id=f"{TWENTY_FOUR}.panel+nudge", evidence=True, model_fallback=True)
        readings.append({"after_seconds": elapsed, "text": nudged.get("text"),
                         "output": nudged.get("output"), "box": nudged.get("box"),
                         "height": nudged.get("height"), "after_pointer_nudge": True,
                         "how": nudged.get("how"), "plausible": bool(nudged.get("plausible_clock"))})
        if not any(entry.get("plausible") for entry in readings):
            # Including after the nudge, nothing this item read off the panel was legible.  "The panel still
            # reads 12-hour" is a claim about text the harness never saw, and on 26.04 that is exactly what the
            # readings were: noise from OCR at every band height, and no transcription from the model.  The
            # halves that could be witnessed - the key written, the Settings preview changed - already passed.
            pytest.skip(
                f"no reading of the top panel in this item was legible "
                f"{[(entry.get('text'), entry.get('plausible')) for entry in readings]}, so 'the panel still "
                f"reads 12-hour' is not a claim this harness may make.  The band crops and the model's sheet "
                f"are archived under {TWENTY_FOUR}.")
        followed_after_move = not CLOCK_12.search(nudged.get("text") or "")

        # Versions go with the claim: "the panel does not follow the toggle" is worth reporting as a
        # regression only if it is known which cosmic-settings and cosmic-panel drew the strip.  Every
        # reading is archived as a strip crop for the same reason - the verdict is about the drawn text,
        # and this UI's OCR misreads small text elsewhere (`Device name` -> `pevice name`).
        versions = run_witness(VERSION_QUERY)["answer"]
        mechanism = (
            "the strip redraws 24-hour **after a pointer nudge**, so the value reaches the applet and only "
            "the damage is missing - the same stale-repaint class as the dropdown report"
            if followed_after_move else
            "a pointer nudge changes nothing either, so the applet is not applying the value at all")
        pytest.fail(
            f"the top panel still reads 12-hour {PANEL_GRACE_SECONDS[-1]} s after the toggle, "
            f"although {MILITARY_KEY} was written and the Settings preview changed. {mechanism}. "
            f"Drawn by: {versions}. Known good, same release, older builds: {' '.join(GOOD_ON)}. "
            f"Strip crops of every reading are in this bundle. Readings: {readings}")
    finally:
        result.data["panel_readings"] = readings
        if toggled:
            settings.act("24-hour time", item_id=f"{TWENTY_FOUR}.revert2",
                         config_roots=(CONFIG_ROOT, STATE_ROOT))


#: the row one level deeper than the Date & time page, and the sub-page that holds it.  Both names come
#: from what the screen draws, not from the checklist's wording.
APPLET_PAGE = "Date & time applet"
SECONDS_ROW = "Seconds"
#: the key the row writes, named by measuring rather than guessing: toggling the row on 2026-12-24 left
#: `com.system76.CosmicAppletTime/v1/show_seconds = false` on both lab boxes.  Before that toggle the key
#: did not exist on a fresh install at all, since COSMIC stores a key only once it differs from its default.
SECONDS_KEY = "com.system76.CosmicAppletTime/v1/show_seconds"
CLOCK_SECONDS = re.compile(r"\d{1,2}:\d{2}:\d{2}(?![\d:])")
#: Why the trailing `(?![\d:])` instead of `\\b`: the preview draws its clock as `3:18:36PM`, with no space
#: before the meridiem, and `\\b` after the digits demands a non-word character - so a pattern that looked
#: correct rejected a clock that was showing seconds.  Measured on 10.17.90.120 on 2026-12-24, where the
#: assertion failed on the string `December 24, 2026 at 3:18:36PM`.
#:
#: Seconds as tesseract actually reads them: punctuation where a digit should be.  Measured on 10.17.90.120
#: (24.04) on 2026-12-26, bundle `20261226T063438Z-eaa5ff`, where this item **failed** on the page's own words:
#:
#:     December 26, 2026 1:12:;04AM
#:
#: That clock shows seconds - `1:12` then a colon, then a `;` misread for a digit, then `04` - and the strict
#: pattern above cannot match it.  So the failure was this harness's reading, and it was reported as the
#: product's.  The tolerance is deliberately narrow: **punctuation only**, one to three characters, between the
#: minutes and the seconds digits.  A clock without seconds separates the time from everything else with
#: whitespace (`1:12 AM`, `22:30`), which this cannot cross, and a stray date like `1:12, 2026` is excluded
#: because a space follows the comma.
CLOCK_SECONDS_NOISY = re.compile(r"\d{1,2}:\d{2}[^\w\s]{1,3}\d{1,2}(?![\d:])")


def _seconds_in(text: str) -> dict:
    """Whether a seconds field is present in this read, and how sure of that the read allows the harness to be.

    `seen` is `True`, `False`, or `None`:

    * `True` - a seconds field is there, read exactly or through punctuation noise, with the matched span;
    * `False` - the clock reads **cleanly** and has no seconds, which is a claim about the product;
    * `None` - there is no well-formed clock in this text at all, so nothing may be claimed either way.

    That third case is why an item skips instead of failing: on this UI a garbled time string has looked like a
    missing feature more than once, and "I cannot read it" and "it is not there" have to stay separate sentences.
    """
    exact = CLOCK_SECONDS.search(text)
    if exact:
        return {"seen": True, "how": "exact", "token": exact.group(0)}
    noisy = CLOCK_SECONDS_NOISY.search(text)
    if noisy:
        return {"seen": True, "how": "through punctuation noise", "token": noisy.group(0)}
    clean = CLOCK_12.search(text) or CLOCK_24.search(text)
    if clean:
        return {"seen": False, "how": "clean clock, no seconds", "token": clean.group(0)}
    return {"seen": None, "how": "no well-formed clock in this read", "token": None}


@pytest.fixture
def applet_page(settings, clock_page):
    """Date & time applet, reached from Date & time, or a skip naming the hop that failed.

    `clock_page` is in the signature because this is a third level: Time & language -> Date & time ->
    Date & time applet.  An earlier attempt at item 33 searched the middle page and skipped, which is how
    the control stayed untested for as long as it did.
    """
    sub = settings.open_subpage(APPLET_PAGE, item_id=SECONDS)
    if not sub.success:
        pytest.skip(f"{APPLET_PAGE!r} did not open from the Date & time page: {sub.summary}")
    return sub


def _seconds_state() -> str:
    """`show_seconds` as the store states it: "true" or "false".

    COSMIC writes one file per key only once a value differs from the default, so an untouched box has no
    such file at all - measured, the fresh 24.04 install listed only `first_day_of_week` and
    `military_time`.  Absent is read as "false" because that is what the box was showing: a panel clock of
    `Dec 24, 11:52`, no seconds field, on a machine where the key did not exist.
    """
    stored = read_config_value(CONFIG_ROOT, SECONDS_KEY)
    if stored is None:
        return "false"
    return "true" if "true" in stored.lower() else "false"


def _set_seconds(settings, on: bool, *, item_id: str) -> dict:
    """Put `show_seconds` where the caller wants it, witnessed by the stored value, not by pixels.

    Two attempts, because the state not moving after one click has been measured here and leaving the box in
    the wrong state is worse than one more click: it makes the next test's precondition wrong, which is how a
    run starts reporting things that never happened.  The return value says how many clicks it took.
    """
    start = _seconds_state()
    wanted = "true" if on else "false"
    clicks, last = 0, None
    current = start
    while current != wanted and clicks < 2:
        # The row lives on the applet's pane, and a caller may be here after closing that pane to read
        # something else - which is how a cleanup click lands on the parent page, changes nothing, and leaves
        # the box in the wrong state for every later test.  So the pane is opened when its row is not on
        # screen, and the word is the thing that says whether it is.
        here = settings.content_words(item_id=item_id).get("text", "")
        if SECONDS_ROW.lower() not in here.lower():
            settings.open_subpage(APPLET_PAGE, item_id=f"{item_id}.pane")
        last = settings.act(SECONDS_ROW, item_id=f"{item_id}.click{clicks}",
                            config_roots=(CONFIG_ROOT, STATE_ROOT))
        clicks += 1
        current = _seconds_state()
    return {"from": start, "to": current, "clicked": bool(clicks), "clicks": clicks,
            "reachable": (last.success if last else None), "result": last}


def _close_pane(settings, *, item_id: str) -> dict:
    """Close the applet's pane, and prove it by the parent page's clock line coming back.

    The pane **covers** the Date & time page's preview: measured on 2026-12-24, with the pane open the
    content words hold no clock text at all (`oe time applet Date & > Close Date & time ...`), while the
    same page without the pane reads `December 24, 2026 at 2:02PM`.  A preview assertion made while the pane
    is open can therefore only ever fail, which is exactly what the first version of this test did.
    """
    clicked = settings.act("Close", item_id=item_id, config_roots=())
    text = settings.content_words(item_id=item_id).get("text", "")
    how = "Close row" if clicked.success else "Escape"
    if not (CLOCK_12.search(text) or CLOCK_24.search(text)):
        key("esc")
        time.sleep(1.0)
        text = settings.content_words(item_id=item_id).get("text", "")
        how = "Escape"
    return {"closed_by": how, "preview_text": text}


def _reopen_pane(settings, *, item_id: str) -> bool:
    """Open the applet's pane again, and check by its own row word rather than by the open's witness.

    `open_subpage`'s witness is "the content words changed", which says nothing useful about a pane that may
    already be open, so the row word is the thing to look for.
    """
    settings.open_subpage(APPLET_PAGE, item_id=item_id)
    text = settings.content_words(item_id=item_id).get("text", "")
    return SECONDS_ROW.lower() in text.lower()


def _restore_seconds(settings, wanted_state: str, *, item_id: str) -> None:
    """Put the store back the way it was found, and say out loud when that did not happen."""
    back = _set_seconds(settings, wanted_state == "true", item_id=item_id)
    if back["to"] != wanted_state:
        print(f"[time] WARNING: {SECONDS_KEY} left at {back['to']!r}, was {wanted_state!r}", flush=True)


def test_the_applet_page_names_a_seconds_row(settings, applet_page):
    """The control exists, and this is what the row is called on screen.

    Measured on 10.17.90.120 on 2026-12-24 (probe run `20261224T210754Z-13d40d`): the sub-page's own
    column reads `Date` (y 290), `Day of week` (y 339) and `Seconds` (x 1142, y 387, conf 96.6).  Nothing
    about the row was assumed: the sub-page was opened by its drawn name and its words were read.
    """
    content = settings.content_words(item_id=SECONDS)
    text = content.get("text", "")
    if SECONDS_ROW.lower() not in text.lower():
        pytest.skip(f"the {APPLET_PAGE!r} page shows no {SECONDS_ROW!r} row; words read: {text[:300]!r}")
    settings.artifacts.record_item(
        SECONDS, status="passed", summary=f"{APPLET_PAGE!r} offers a {SECONDS_ROW!r} row",
        metadata={"subpage_opened_by": applet_page.summary, "words": text[:300]})


def test_the_seconds_row_writes_the_time_applets_key(settings, applet_page):
    """The row's meaning, witnessed in the store: on screen `Seconds`, in the store `show_seconds`.

    This is the level the assertion should live at once the key is known - a click aimed by the row's word,
    and a verdict read out of the file the applet owns.
    """
    start = _seconds_state()
    move = _set_seconds(settings, start != "true", item_id=SECONDS)
    try:
        assert move["reachable"], (
            f"the {SECONDS_ROW!r} row on the {APPLET_PAGE!r} pane could not be clicked: {move} - the pane's "
            f"rows are `Date`, `Day of week` and `Seconds` in a column at x 1142")
        assert move["to"] != move["from"], (
            f"clicking {SECONDS_ROW!r} left {SECONDS_KEY} at {move['to']!r}, so the aim did not reach a "
            f"switch - the pane's rows are `Date`, `Day of week` and `Seconds` at x 1142")
    finally:
        _restore_seconds(settings, start, item_id=f"{SECONDS}.restore")


def test_seconds_appear_in_the_settings_preview(settings, applet_page):
    """First half of item 33: the Date & time page's preview gains a seconds field.

    The pane is closed before the preview is read, for the reason in `_close_pane`.  And a page that shows
    no clock at all is reported as this test's own limit rather than as a product fault, because the
    assertion below is only meaningful once a clock has been read from it.
    """
    start = _seconds_state()
    # The precondition is established, not trusted.  Without this, one test that failed between setting the
    # switch and restoring it makes the next one read a box that is already showing seconds, and the verdict
    # becomes a record of what the previous test did - which is what happened on 2026-12-24 when an earlier
    # test's cleanup could not reach its row and this test skipped for that reason alone.
    _set_seconds(settings, False, item_id=f"{SECONDS}.preview-off")
    move = _set_seconds(settings, True, item_id=f"{SECONDS}.preview-on")
    try:
        assert move["to"] == "true", (
            f"could not get {SECONDS_KEY} to read true: {move} - the row is on the {APPLET_PAGE!r} pane, so "
            f"a pane that did not open or closed early shows this as a row that cannot be reached")
        pane = _close_pane(settings, item_id=f"{SECONDS}.preview-close")
        text = pane["preview_text"]
        reading = _seconds_in(text)
        if reading["seen"] is None:
            # One more look before the assertion, for the reason the panel band taught on 26.04: the same crop
            # reads as 52 legible characters in one capture and `I ea ae eee` in the next.
            again = settings.content_words(item_id=f"{SECONDS}.preview-reread").get("text", "")
            if CLOCK_12.search(again) or CLOCK_24.search(again):
                print(f"[time] the preview's first read held no well-formed clock ({text[:120]!r}); "
                      f"re-read: {again[:120]!r}", flush=True)
                text, reading = again, _seconds_in(again)
        if reading["seen"] is None:
            pytest.skip(
                f"the Date & time page's preview could not be read well enough to say whether its clock has "
                f"seconds (pane closed by {pane['closed_by']}), so this half cannot be judged; words: {text[:240]!r}")
        if reading["how"] == "through punctuation noise":
            print(f"[time] the preview's seconds field read through OCR noise: {reading['token']!r} "
                  f"in {text[:120]!r}", flush=True)
        assert reading["seen"] is True, (
            f"{SECONDS_KEY} reads true, the page is showing a clock that reads cleanly "
            f"({reading['token']!r}), and that clock has no seconds field: {text[:240]!r}.  Drawn by: "
            f"{run_witness(VERSION_QUERY)['answer']}")
    finally:
        # The row lives on the pane, and this test closed the pane to read the preview, so the pane has to be
        # opened again before the setting can be put back.  Forgetting that leaves the box showing seconds
        # for every later test, which is how one test's cleanup becomes the next test's wrong precondition.
        if not _reopen_pane(settings, item_id=f"{SECONDS}.preview-reopen"):
            print(f"[time] WARNING: the {APPLET_PAGE!r} pane could not be reopened, so {SECONDS_KEY} may be "
                  f"left at {move['to']!r} instead of {start!r}", flush=True)
        _restore_seconds(settings, start, item_id=f"{SECONDS}.preview-restore")


def test_seconds_appear_in_the_top_panel(settings, applet_page):
    """Second half of item 33, in its own test for the reason item 32's halves are split.

    On this UI a time-format change has followed in the preview while the panel did not, so one test
    covering both would report "seconds are broken" and name the wrong half.  The pointer nudge is here for
    the other half of the same discipline: "not updated" and "not redrawn" are different bugs, and a nudge
    cannot dirty the comparison (the cursor never appears in a capture, measured), so a seconds field that
    only shows after a move is the stale-repaint class, not a broken setting.
    """
    start = _seconds_state()
    before = settings.panel_band(item_id=SECONDS, evidence=True, model_fallback=True)
    before_text = before.get("text") or ""
    # Established, not trusted, for the reason in the preview test: the panel half was skipped on
    # 2026-12-24 because an earlier test's cleanup had left seconds on, and the skip message contained the
    # panel reading `Dec 24, 4:01:45 PM` - a clock with seconds, which is the behaviour this item claims.
    # A box that starts in the post-state cannot show the change, so the pre-state is put in place first.
    _set_seconds(settings, False, item_id=f"{SECONDS}.panel-off")
    before = settings.panel_band(item_id=f"{SECONDS}.panel-off-read", evidence=True, model_fallback=True)
    before_text = before.get("text") or ""
    move = _set_seconds(settings, True, item_id=f"{SECONDS}.panel-on")
    readings: list[dict] = []
    try:
        assert move["to"] == "true", (
            f"could not get {SECONDS_KEY} to read true: {move}")
        if _seconds_in(before_text)["seen"]:
            print(f"[time] WARNING: {SECONDS_KEY} read false and the panel still showed seconds "
                  f"({before_text!r}); the claim tested here is the on direction, so this is noted and "
                  f"not failed", flush=True)

        elapsed = 0
        for wait in PANEL_GRACE_SECONDS:
            time.sleep(max(0.0, wait - elapsed))
            elapsed = wait
            band = settings.panel_band(item_id=f"{SECONDS}.panel+{wait}", evidence=True, model_fallback=True)
            text = band.get("text") or ""
            readings.append({"after_seconds": wait, "text": text,
                             "seconds": _seconds_in(text)["seen"] is True,
                             "seconds_how": _seconds_in(text)["how"],
                             "how": band.get("how"), "plausible": bool(band.get("plausible_clock"))})
            if _seconds_in(text)["seen"] is True:
                return

        box = before.get("box") or [0, 0, 0, 0]
        settings.nudge_pointer(box[0] + box[2] // 2, box[1] + box[3] + 30)
        time.sleep(1.0)
        nudged = settings.panel_band(item_id=f"{SECONDS}.panel+nudge", evidence=True, model_fallback=True)
        nudged_text = nudged.get("text") or ""
        readings.append({"after_seconds": elapsed, "text": nudged_text,
                         "seconds": _seconds_in(nudged_text)["seen"] is True,
                         "after_pointer_nudge": True,
                         "how": nudged.get("how"), "plausible": bool(nudged.get("plausible_clock"))})
        if not any(entry.get("plausible") for entry in readings):
            # Same rule as the 24-hour half: seconds in the panel is a claim about drawn text, and every
            # reading of it here was illegible, so the item cannot be judged either way.
            pytest.skip(
                f"no reading of the top panel in this item was legible "
                f"{[(entry.get('text'), entry.get('plausible')) for entry in readings]}, so 'the panel shows no "
                f"seconds' is not a claim this harness may make.  {SECONDS_KEY}={move['to']} is witnessed in the "
                f"config; the band crops and the model's sheet are archived under {SECONDS}.")
        mechanism = (
            "the strip shows seconds **after a pointer nudge**, so the value reached the applet and only the "
            "damage is missing - the stale-repaint class, measured across this UI"
            if _seconds_in(nudged_text)["seen"] is True else
            "a pointer nudge changes nothing either, so the applet is not applying the value at all")
        pytest.fail(
            f"{SECONDS_KEY} reads true and {PANEL_GRACE_SECONDS[-1]} s later the panel still reads "
            f"{readings[-2]['text']!r} (it read {before_text!r} before the switch).  {mechanism}.  Drawn by: "
            f"{run_witness(VERSION_QUERY)['answer']}.  Strip crops of every reading are in this bundle under "
            f"{SECONDS}.  Readings: {readings}")
    finally:
        try:
            settings.artifacts.record_item(
                SECONDS, summary=f"{SECONDS_KEY}={move['to']}; panel: "
                                 f"{[entry['text'] for entry in readings]}",
                metadata={"readings": readings, "stored_before": start})
        except Exception as error:                        # noqa: BLE001 - bookkeeping decides no verdict
            print(f"[time] could not record the panel readings: {error}", flush=True)
        _restore_seconds(settings, start, item_id=f"{SECONDS}.panel-restore")
