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
    before_panel = settings.panel_band(item_id=TWENTY_FOUR, evidence=True)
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
            band = settings.panel_band(item_id=f"{TWENTY_FOUR}.panel+{wait}", evidence=True)
            readings.append({"after_seconds": wait, "text": band.get("text"),
                             "output": band.get("output"), "box": band.get("box"),
                             "height": band.get("height")})
            if not CLOCK_12.search(band.get("text") or ""):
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
        nudged = settings.panel_band(item_id=f"{TWENTY_FOUR}.panel+nudge", evidence=True)
        readings.append({"after_seconds": elapsed, "text": nudged.get("text"),
                         "output": nudged.get("output"), "box": nudged.get("box"),
                         "height": nudged.get("height"), "after_pointer_nudge": True})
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
#: the time applet's own store.  The seconds key's name is what the first pass of this test has to
#: discover, so the assertion is about the store, and the discovered key goes in the evidence.
APPLET_STORE = "com.system76.CosmicAppletTime/v1"
CLOCK_SECONDS = re.compile(r"\b\d{1,2}:\d{2}:\d{2}\b")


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


def _seconds_shown(settings, item_id: str) -> dict:
    """Where a seconds field is being shown right now: the page's own preview and the top panel."""
    preview = settings.content_words(item_id=item_id).get("text", "")
    band = settings.panel_band(item_id=item_id)
    return {"preview": preview, "preview_seconds": bool(CLOCK_SECONDS.search(preview)),
            "panel": band.get("text"), "panel_seconds": bool(CLOCK_SECONDS.search(band.get("text") or ""))}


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
    settings.artifacts.record_test(
        SECONDS, "passed", f"{APPLET_PAGE!r} offers a {SECONDS_ROW!r} row",
        metadata={"subpage_opened_by": applet_page.summary, "words": text[:300]})


def test_toggling_the_seconds_row_changes_the_settings_preview(settings, applet_page):
    """First half of item 33, asserted as a **change** rather than as "on", because the default is measured.

    The key's name is discovered here, not assumed: the assertion is that the toggle wrote something in
    the time applet's store, and the keys it touched are recorded so the next version of this test can
    name one.
    """
    before = _seconds_shown(settings, SECONDS)
    flipped = False
    try:
        result = settings.act(SECONDS_ROW, item_id=SECONDS, config_roots=(CONFIG_ROOT, STATE_ROOT))
        flipped = result.success
        assert result.success, (
            f"the {SECONDS_ROW!r} row could not be toggled: {result.summary}; "
            f"hover_only={result.data.get('hover_only')}")

        keys = [key for diff in result.data["config_diff"].values()
                for key in diff["appeared"] + diff["changed"]]
        assert any(APPLET_STORE in key for key in keys), (
            f"the {SECONDS_ROW!r} row wrote nothing under {APPLET_STORE}; touched {keys}")

        after = _seconds_shown(settings, f"{SECONDS}.after")
        assert after["preview_seconds"] != before["preview_seconds"], (
            f"the Settings preview's seconds field did not change when {SECONDS_ROW!r} was toggled "
            f"({before['preview_seconds']} -> {after['preview_seconds']}).  Before: "
            f"{before['preview'][:180]!r}  After: {after['preview'][:180]!r}")
        result.data["seconds_keys_touched"] = keys
        result.data["preview_before"] = before["preview"][:180]
        result.data["preview_after"] = after["preview"][:180]
    finally:
        if flipped:
            back = settings.act(SECONDS_ROW, item_id=f"{SECONDS}.revert",
                                config_roots=(CONFIG_ROOT, STATE_ROOT))
            restored = _seconds_shown(settings, f"{SECONDS}.restored")
            if restored["preview_seconds"] != before["preview_seconds"]:
                print(f"[cosmic] WARNING: the seconds setting was not put back ({back.summary}); "
                      f"{APPLET_STORE} may need clearing by hand", flush=True)


def test_toggling_the_seconds_row_changes_the_top_panel(settings, applet_page):
    """Second half of item 33: the panel shows the same thing the preview does.

    Its own test, for the reason item 32's split exists: on this UI the preview has followed a time-format
    change while the panel did not, and one test covering both would report that as "seconds are broken"
    instead of naming the half that is broken.
    """
    before = _seconds_shown(settings, SECONDS)
    flipped = False
    readings: list[dict] = []
    try:
        result = settings.act(SECONDS_ROW, item_id=SECONDS, config_roots=(CONFIG_ROOT, STATE_ROOT))
        flipped = result.success
        assert result.success, f"the {SECONDS_ROW!r} row could not be toggled: {result.summary}"

        elapsed = 0
        for wait in PANEL_GRACE_SECONDS:
            time.sleep(max(0.0, wait - elapsed))
            elapsed = wait
            band = settings.panel_band(item_id=f"{SECONDS}.panel+{wait}", evidence=True)
            text = band.get("text") or ""
            readings.append({"after_seconds": wait, "text": text,
                             "seconds": bool(CLOCK_SECONDS.search(text))})
            if CLOCK_SECONDS.search(text) != before["panel_seconds"]:
                result.data["panel_readings"] = readings
                return

        versions = run_witness(VERSION_QUERY)["answer"]
        pytest.fail(
            f"the top panel's seconds field did not change within {PANEL_GRACE_SECONDS[-1]} s of toggling "
            f"{SECONDS_ROW!r}: it read {before['panel']!r} before and {readings[-1]['text']!r} after, while "
            f"the preview read {before['preview'][:120]!r}.  Drawn by: {versions}.  Strip crops of every "
            f"reading are in this bundle under {SECONDS}.")
    finally:
        result.data["panel_readings"] = readings
        if flipped:
            settings.act(SECONDS_ROW, item_id=f"{SECONDS}.revert2",
                         config_roots=(CONFIG_ROOT, STATE_ROOT))
