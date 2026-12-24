#!/usr/bin/env python3
"""Where is the seconds switch?  Item 33's control, measured before anything asserts about it.

    - [ ] Toggling seconds takes effect in Settings preview and on top panel.

The suite has skipped this item twice with the same reason - the Date & time page draws no seconds
switch - and the words in that skip reason contain `> applet Date & time settings`, which is a row
that opens something.  The person watching the box on 2026-12-24 said where that row goes: the
seconds control is under the **Date & time applet** subsection, a part of the page this harness had
never opened.  A skipped item whose control was never looked for is not a finding about COSMIC, so
this probe goes looking, and changes nothing while doing it:

    1. Time & language -> Date & time, printing the page's words;
    2. that page's rows that carry an opening marker, with their aims - which is where the applet row
       is found rather than assumed;
    3. the applet sub-page, opened, with its words and its own rows;
    4. the applet's config keys (`com.system76.CosmicAppletTime/v1/...`), because that is where
       item 33's witness has to come from: the seconds value is the applet's, and the panel's clock is
       the same applet drawing the same value.  `military_time` already lives there, which is what
       made item 32's config half witnessable at all.

Nothing is clicked beyond the navigation, and the config snapshot is taken twice to prove that: if
the snapshot differs, this probe disturbed the box and says so.

| verdict | meaning |
| --- | --- |
| `applet sub-page reached` | item 33's control is reachable - the words printed here name it |
| `applet row not found` | the row is not where the skip reason said - the words printed here show what is |
| `sub-page opened, no rows` | the switch is on that page but not in a row this probe lists |

Run: ``.venv/bin/python probes/time_applet_settings.py``
"""
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.displays import positions  # noqa: E402
from harness.cosmic.rows import content_box  # noqa: E402
from harness.cosmic.state import (CONFIG_ROOT, read_config_value, snapshot_config)  # noqa: E402
from harness.dotool import key  # noqa: E402
from harness.gui.ocr import OcrUnavailable, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "time.seconds_in_preview_and_panel"
#: the Date & time card inside Time & language, measured by the item-32 tests
CARD = "Date & time"
#: what the row under that card is called, from the words the page itself read on 2026-12-24
#: (`... day of week First Sunday > applet Date & time settings`)
APPLET_ROW = "Date & time applet"
#: what COSMIC draws on a row that opens something (measured in this same page's reads:
#: `Time zone > Time America/Denver`)
OPEN_MARKS = (">", "›", "v")
#: keys worth printing, as substrings: the applet that owns the clock, and the settings page's own keys
KEY_FILTERS = ("CosmicAppletTime", "CosmicSettings")


def words_of(workflow, step: str):
    frame, _ = workflow._shoot(ITEM, "verify", step)
    if frame is None:
        return frame, None, []
    box = content_box(workflow.window) if workflow.window else None
    try:
        return frame, box, words_in_region(frame, box) if box else []
    except OcrUnavailable:
        return frame, box, None


def print_words(words) -> None:
    for word in words or []:
        print(f"    {word.word!r} conf={word.conf:.1f} @ {list(word.box)}", flush=True)


def rows_with_markers(box, words) -> list[dict]:
    """Content rows whose line carries an opening marker, with the marker's own box.

    Listing them rather than guessing their names is the point: the applet row has to be found where
    the screen puts it, and a row this probe cannot see is a gap it should report.
    """
    if not words:
        return []
    marks = [word for word in words
             if word.word.strip() in OPEN_MARKS and word.box[0] > box[0] + box[2] * 0.3]
    rows, seen = [], []
    for mark in marks:
        centre_y = mark.box[1] + mark.box[3] // 2
        line = [word for word in words
                if abs((word.box[1] + word.box[3] // 2) - centre_y) < 12
                and word.box[0] < mark.box[0]]
        if not line or any(abs(centre_y - previous) < 14 for previous in seen):
            continue
        seen.append(centre_y)
        rows.append({"label": " ".join(entry.word for entry in
                                       sorted(line, key=lambda entry: entry.box[0])),
                     "aim": [mark.box[0] + mark.box[2] + 4, centre_y]})
    return sorted(rows, key=lambda row: row["aim"][1])


def applet_keys() -> dict:
    """The applet's stored keys and their values, which are what item 33's verdict asserts on.

    `snapshot_config` gives size+hash for every file, which is the right thing for a diff and the
    wrong thing for reading: one file per key means the text *is* the value, so the value is read
    alongside it (`military_time` reads `true`/`false`, and the seconds key will read the same way).
    """
    snapshot = snapshot_config(CONFIG_ROOT)
    values = {}
    for key in snapshot:
        if any(marker in key for marker in KEY_FILTERS):
            values[key] = read_config_value(CONFIG_ROOT, key)
    return values


def open_applet_row(workflow, words) -> tuple[bool, str, str]:
    """Open the applet subsection and prove it opened by what the content now reads.

    The row's own words, read from the page on 2026-12-24 (run `20261224T210205Z-aad75d`):
    `Date`(x 806) `&`(840) `time`(854) `applet`(887, conf 96.4) `settings`(932), all at y 633-634, with
    the `>` COSMIC puts on a row that opens something at `[1401, 632]`.  `open_subpage` should find it -
    its rule is that every token of the label appears to the right on one line, and a row may carry more
    words than the label - so the word aim below is a fallback for the two ways this has actually failed:
    a click that changes nothing (measured at 21:03 the same day, `'Date & time': 0 px, 0 new words` on a
    row that had just been aimed at), and a page whose frames read as nothing but `.`, `/` and `~` at
    conf 41-81 - which happened on this box while it was holding a vertical display arrangement, though
    that correlation is as far as the evidence goes.
    """
    before = workflow.content_words(item_id=f"{ITEM}.before-applet").get("text", "")
    opened = workflow.open_subpage(APPLET_ROW, item_id=f"{ITEM}.applet")
    if opened.success:
        return True, f"open_subpage: {opened.summary}", before
    for word in ("settings", "applet"):
        hits = [entry for entry in words if entry.word.strip().lower() == word]
        if not hits:
            continue
        hit = hits[-1]
        aim = (hit.box[0] + hit.box[2] // 2, hit.box[1] + hit.box[3] // 2)
        workflow._click_frame(aim[0], aim[1], note=f"row word {word!r}")
        after = workflow.content_words(item_id=f"{ITEM}.after-applet").get("text", "")
        if after and after != before:
            return True, f"word aim {word!r} @ {list(aim)}: content changed", before
        key("esc")
        time.sleep(0.6)
    return False, "no aim changed the content", before


def main() -> int:
    artifacts = RunArtifacts.create("/tmp/opencode/time-applet-runs",
                                    metadata={"probe": "time_applet_settings"})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)

    #: Start from a known session state.  The run at 21:04 reported `0 px changed` for the navigation to
    #: the Time page because the run a minute earlier had left Settings open on it, which makes the
    #: "before" frames the same pictures as the "after" ones and every content-change witness vacuous.
    workflow.close_settings(item_id=ITEM)
    #: And say what the desktop looks like, because every coordinate below assumes the box's intended
    #: layout: found at 21:0x holding `HDMI-A-1 (0,0) / eDP-1 (0,1080)`, a vertical stack that made the
    #: frames on this page unreadable.
    print(f"arrangement: {positions()}", flush=True)

    keys_before = applet_keys()
    print("config keys before:", flush=True)
    # `stored_key`, not `key`: `key` is the dotool keystroke function this probe imports, and shadowing
    # it here is the kind of bug that only shows up on the branch that presses Escape.
    for stored_key, value in sorted(keys_before.items()):
        print(f"  {stored_key} = {value}", flush=True)

    if not workflow.open_settings(item_id=ITEM).success:
        print("VERDICT: applet row not found - Settings did not open", flush=True)
        return 1
    nav = workflow.go_to_page("time", item_id=ITEM)
    print(f"page time: {nav.success} {nav.summary}", flush=True)
    if not nav.success:
        artifacts.finalize(status="failed")
        return 1
    card = workflow.open_subpage(CARD, item_id=ITEM)
    print(f"card {CARD!r}: {card.success} {card.summary}", flush=True)
    if not card.success:
        workflow.close_settings(item_id=ITEM)
        artifacts.finalize(status="failed")
        return 1

    _, box, words = words_of(workflow, "date-time-page")
    print(f"words on the {CARD!r} page:", flush=True)
    print_words(words)
    print(f"rows with an opening marker on the {CARD!r} page:", flush=True)
    for row in rows_with_markers(box, words):
        print(f"  {row['label']!r} aim={row['aim']}", flush=True)

    reached, how, _ = open_applet_row(workflow, words)
    print(f"row {APPLET_ROW!r}: {reached} ({how})", flush=True)
    if not reached:
        # The rows the page actually offers are the useful part of a failure, so they are printed
        # above rather than only the phrase that missed.
        print("VERDICT: applet row not found - the rows above are what this page offers", flush=True)
        workflow.close_settings(item_id=ITEM)
        artifacts.finalize(status="failed")
        return 1

    _, applet_box, applet_words = words_of(workflow, "applet-page")
    print(f"words on the {APPLET_ROW!r} page:", flush=True)
    print_words(applet_words)
    print(f"rows with an opening marker on that page:", flush=True)
    for row in rows_with_markers(applet_box, applet_words):
        print(f"  {row['label']!r} aim={row['aim']}", flush=True)
    text = " ".join(word.word for word in (applet_words or []))
    print(f"seconds word present on the applet page: {'econd' in text}", flush=True)

    workflow.close_settings(item_id=ITEM)
    keys_after = applet_keys()
    if keys_after != keys_before:
        changed = {key: (keys_before.get(key), keys_after.get(key))
                   for key in set(keys_before) | set(keys_after)
                   if keys_before.get(key) != keys_after.get(key)}
        print(f"WARNING: this probe changed config without actuating anything: {changed}", flush=True)
    else:
        print("config unchanged by this probe (snapshot identical)", flush=True)
    artifacts.finalize(status="passed")
    print("VERDICT: applet sub-page reached - the words above name what is on it", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
