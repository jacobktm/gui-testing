"""Checklist item 36: changing the hostname works (check the terminal prompt).

    Changing hostname works (check terminal prompt).

Label measured on 10.17.90.120 (24.04, 2026-12-22): the field is **Device name** on System & accounts
-> **About**, whose page reads `About Device name pop-os This name appears to other network or
Bluetooth devices ... Hardware model System76 Bonobo WS (bonw16)`.  The first probe asked for
"Hostname", "Host name" and "Computer name" and found none of them, which is what the label probes in
this suite are for.

The two claims are separate tests, because the measurements separated them:

* **the field takes text** - a locator claim.  Measured: clicking the value on that row and typing
  changed 3127 px inside the row's own band, so the entry does accept input at that aim;
* **the system changes** - the product claim, witnessed by `hostnamectl --static` and by `$HOSTNAME`
  in a fresh shell, which is what the checklist's "check terminal prompt" means in a form that is not
  a photograph of a desktop.  Measured on this box: after typing, after Enter, after Tab and after a
  blur click 4 s later, `hostnamectl --static` still read `pop-os`.

Keeping them apart is the point.  If the locator breaks, the first test goes red and the second one's
evidence is meaningless; if the locator is fine and the hostname never moves, the second test is a
product finding and says so with the row text, the aim and the three commit attempts in its payload.

This test changes the machine's identity, so it restores the original name in `finally` - a half-set
hostname breaks ssh and every later item on the box.  It is marked `destructive`, so it only runs when
the runner has armed the box.
"""
from __future__ import annotations

import pytest

from harness.cosmic.state import run_witness

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ITEM = "system.hostname_changes"
LABEL = "Device name"
STATIC = "hostnamectl --static"
PROMPT = 'bash -lc \'echo "${HOSTNAME}"\''


@pytest.fixture
def about_page(settings):
    nav = settings.go_to_page("system", item_id=ITEM)
    if not nav.success:
        pytest.skip(f"System & accounts unreachable: {nav.summary}")
    sub = settings.open_subpage("About", item_id=ITEM)
    if not sub.success:
        pytest.skip(f"About sub-page did not open: {sub.summary} "
                    f"new words={((sub.data or {}).get('new_words') or [])[:12]}")
    return sub


@pytest.fixture
def original_name():
    answer = run_witness(STATIC)["answer"]
    if not answer:
        pytest.skip(f"{STATIC!r} returned nothing")
    return answer


def _candidate(original: str) -> str:
    name = (original + "-gt")[:60]
    if name == original:
        pytest.skip(f"{original!r} is already 60 characters; no room for a candidate name")
    return name


def test_the_device_name_field_takes_typed_text(settings, about_page, original_name):
    """The locator claim, with no dependency on the product applying anything."""
    candidate = _candidate(original_name)
    try:
        typed = settings.type_into(LABEL, candidate, item_id=ITEM, submit="none",
                                   value=original_name)
        assert typed.success, (
            f"the {LABEL!r} entry never showed {candidate!r}: {typed.summary}; row evidence "
            f"{(typed.data or {}).get('row_text_after_typing')!r}, aim "
            f"{(typed.data or {}).get('aim')} ({(typed.data or {}).get('aim_on')})")
    finally:
        settings.type_into(LABEL, original_name, item_id=f"{ITEM}.undo", submit="enter",
                           value=candidate)


def test_a_typed_device_name_reaches_the_system_and_a_new_shell(settings, about_page,
                                                                original_name):
    """The product claim: what the checklist actually asks, witnessed out of band."""
    candidate = _candidate(original_name)
    try:
        typed = settings.type_into(LABEL, candidate, item_id=ITEM, submit="enter",
                                   value=original_name)
        assert typed.success, (
            f"not tested: the entry did not take the text, so the system assertion below would be "
            f"about a click that missed - {typed.summary}")

        after = run_witness(STATIC)
        assert after["returncode"] == 0, after
        if after["answer"] != candidate:
            # One more commit route before calling it a fault: COSMIC's own text rows sometimes commit
            # on focus-out rather than Enter, which was measured to matter on this page.
            blurred = settings.type_into(LABEL, candidate, item_id=f"{ITEM}.blur", submit="blur",
                                         value=original_name)
            after = run_witness(STATIC)
            assert after["answer"] == candidate, (
                f"the field accepted {candidate!r} (row read "
                f"{(typed.data or {}).get('row_text_after_typing')!r}, row changed "
                f"{(typed.data or {}).get('row_pixels_after_typing')} px, blur "
                f"{(blurred.data or {}).get('row_text_after_typing')!r}) but `hostnamectl --static` "
                f"still answers {after['answer']!r}")

        prompt = run_witness(PROMPT)
        assert candidate in prompt["stdout"], (
            f"a new shell still reports {prompt['stdout'][:80]!r}, not {candidate!r}")
    finally:
        restored = settings.type_into(LABEL, original_name, item_id=f"{ITEM}.revert",
                                      submit="enter", value=candidate)
        back = run_witness(STATIC)
        if back["answer"] != original_name:
            settings.type_into(LABEL, original_name, item_id=f"{ITEM}.revert-blur", submit="blur",
                               value=candidate)
            back = run_witness(STATIC)
        if back["answer"] != original_name:
            print(f"[cosmic] WARNING: hostname left as {back['answer']!r}, expected "
                  f"{original_name!r} (restore attempts: {restored.summary})", flush=True)


def test_the_about_page_still_reports_the_hardware_it_did(settings, about_page):
    """A guard against the locator clicking the wrong row.

    About lists hardware information.  If a navigation meant to open the name field replaced that page
    with something else, these words are gone - a cheaper alarm than a mis-read hostname, and measured
    to be reachable: one probe's Enter landed on another page entirely.
    """
    content = settings.content_words(item_id=f"{ITEM}.about")
    text = content.get("text", "")
    assert "ardware" in text or "perating" in text, (
        f"the About page no longer reads as hardware/OS information: {text[:200]!r}")
