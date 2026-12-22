"""Checklist item 36: "Changing hostname works (check terminal prompt)."

    System & accounts -> About -> Device name

Two claims in one checkbox, so two tests: the entry has to take the typed name, and the name has to reach
the system - which is what "check terminal prompt" means, and `$HOSTNAME` in a fresh shell is that prompt's
input.

**Where the caret actually comes from**, measured on 10.17.90.120 (24.04, 2026-12-22) after the user
pointed it out: clicking the row's **label** does not edit it.  The keystrokes go to the **search field** at
the top of the sidebar and the content area becomes search results.  That is what this file's first two
versions recorded without recognising it - the row band "changed" by thousands of pixels while typing and
read back `ec ae |` on 24.04 and `Toggle magnifier on/off in applet on the panel e Ye` on 26.04, which is
not a text field, it is another page.  The row carries an **edit affordance** (a pencil) instead, and
`edit_row` reaches the entry through it: it clicks candidate points along the row, types, and accepts only
a point whose keystrokes appear in **that row's own text** while the page is still About.  An entry that
cannot be established is a skip naming its own measurements, never a product verdict.
"""
from __future__ import annotations

import pytest

from harness.cosmic.state import run_witness

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ITEM = "system.hostname_changes"
ROW = "Device name"
#: a phrase that has to stay on screen while the entry is being edited.  If it disappears, the keystrokes
#: navigated - which on this page has already been measured to mean they went to the search field.
PAGE_GUARD = "Hardware model"
STATIC = "hostnamectl --static"
PROMPT = "bash -lc 'echo $HOSTNAME'"


@pytest.fixture
def about_page(settings):
    nav = settings.go_to_page("system", item_id=ITEM)
    if not nav.success:
        pytest.skip(f"System & accounts page unreachable: {nav.summary}")
    sub = settings.open_subpage("About", item_id=ITEM)
    if not sub.success:
        pytest.skip(f"About sub-page did not open on this release: {sub.summary}")
    return sub


@pytest.fixture(scope="module")
def original_hostname():
    name = run_witness(STATIC)["answer"]
    assert name and name != "<no output>", f"cannot read the starting hostname: {name!r}"
    return name


def _edit(settings, value: str, *, item_id: str):
    return settings.edit_row(ROW, value, item_id=item_id, submit="tab", page_guard=PAGE_GUARD,
                             witnesses=(STATIC,))


def test_typing_through_the_rows_edit_affordance_reaches_the_system(settings, about_page,
                                                                   original_hostname):
    """The checkbox's claim, in the order it is written: type a name, then check the system."""
    candidate = f"{original_hostname}-gt"
    result = _edit(settings, candidate, item_id=ITEM)
    if not result.success:
        tried = [(entry["candidate"], entry["row_reads"], entry["page_still_expected"])
                 for entry in result.data["attempts"]]
        pytest.skip(f"the Device name entry could not be established on this release: "
                    f"{result.summary}; candidates tried (where it aimed, what the row read afterwards, "
                    f"whether the page was still About): {tried}")

    try:
        moved = result.data["witness_changes"]
        assert any(entry["after"] == candidate for entry in moved), (
            f"typed {candidate!r} into the entry found at {result.data['focused']} and committed it with "
            f"Tab, but no witness moved: {STATIC} still {run_witness(STATIC)['answer']!r}; the row read "
            f"{result.data['row_after_commit']!r} after commit")

        prompt = run_witness(PROMPT)["answer"]
        assert prompt == candidate, (
            f"{STATIC} reports {run_witness(STATIC)['answer']!r} but a new shell's $HOSTNAME reports "
            f"{prompt!r}: the new name did not reach the prompt")
    finally:
        # A half-set hostname breaks ssh and every later item on this box, so the restore runs whatever
        # the assertions did, and its own failure is printed rather than asserted.
        back = _edit(settings, original_hostname, item_id=f"{ITEM}.restore")
        now = run_witness(STATIC)["answer"]
        if now != original_hostname:
            print(f"[cosmic] WARNING: hostname left as {now!r}, expected {original_hostname!r}: "
                  f"{back.summary}", flush=True)


def test_re_committing_the_stored_name_changes_nothing(settings, about_page, original_hostname):
    """Re-submitting the name that is already stored must not rewrite it or leave the row dirty."""
    result = _edit(settings, original_hostname, item_id=f"{ITEM}.noop")
    if not result.success:
        pytest.skip(f"the entry could not be established: {result.summary}")
    now = run_witness(STATIC)["answer"]
    assert now == original_hostname, (
        f"re-committing {original_hostname!r} changed the stored hostname to {now!r}")
    assert not result.data["witness_changes"], (
        f"re-committing the same name reported a witness change: {result.data['witness_changes']}")


def test_the_about_page_still_reports_the_hardware_it_did(settings, about_page):
    """The hardware rows are the context the hostname row is edited in.

    Recorded rather than asserted on specific strings, because they are this machine's facts: 24.04 read
    `Hardware model  is  lemp12` and `Firmware  2025-07-24 LTS`, 26.04 read `System76 Bonobo WS (bonw16)`.
    If they disappear, this file is being run against a different page than the checklist means.
    """
    words = settings.content_words(item_id=ITEM)
    text = words.get("text", "")
    assert "hardware" in text.lower(), (
        f"the About page no longer reads as the About page; words: {text[:300]}")
    settings.artifacts.save_text(ITEM, "verify", f"About page hardware rows as read on this box: {text[:300]!r}", step="hardware-rows")
