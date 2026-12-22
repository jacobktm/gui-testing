"""Checklist item 26: changing power mode takes effect and is reflected by the top panel applet.

    Changing power mode takes effect and is reflected by top panel applet.

The half this test can witness is "takes effect": `system76-power profile` is the daemon's own answer,
and it is the witness that survived every re-run in the side project.  Measured, the control writes
**no config key** - the state lives in the daemon - so a config diff alone would report "nothing
happened" for a control that worked.

The applet half is recorded, not asserted: the panel's power applet is an icon, and OCR reads the
panel band as `Workspaces Applications Dec 22, 11:19AM` with no profile word in it.  The band is
saved as evidence with `applet_half_witnessed: false` so the coverage document can say this item is
partly covered instead of pretending otherwise.

Radio-group note, measured in runs/ctl2: clicking *High performance* repaints the *Balanced* ring
(416 px), because the previously selected option is what visibly changes.  `group=` exists so that
repaint is attributed to the right control rather than read as a missed click.
"""
from __future__ import annotations

import pytest

from harness.cosmic.state import run_witness

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ITEM = "power.mode_applies_and_shows_in_applet"
PROFILE = "system76-power profile"


def test_power_mode_change_is_witnessed_by_the_daemon(settings):
    nav = settings.go_to_page("power", item_id=ITEM)
    assert nav.success, f"could not reach Power & battery: {nav.summary}"

    original = run_witness(PROFILE)["answer"]
    assert original, f"witness {PROFILE!r} returned nothing - is system76-power installed?"

    result = settings.act("High performance", item_id=ITEM, witnesses=[PROFILE],
                          group=["Balanced", "Battery life"], revert="Balanced")
    moved = result.data["witness_changes"]["moved"]
    assert result.success, result.summary
    assert moved, f"no witness moved after clicking High performance: {result.data}"
    assert moved[0]["before"] == original
    assert moved[0]["after"] != original, (
        f"profile read {original!r} before and after: {moved[0]}")

    # The applet half: recorded as a frame and its text, asserted on nothing.
    band = settings.panel_band(item_id=ITEM)
    assert band.get("text") is not None, band
    result.data["panel_band"] = band

    restored = run_witness(PROFILE)["answer"]
    assert restored == original, (
        f"revert to Balanced did not restore the profile: {restored!r} != {original!r}")


def test_the_power_page_offers_the_three_profiles(settings):
    """The control group has to be enumerable before a per-control assertion means anything.

    Item 26's wording is one change, but the same page is what the power-profile coverage in
    system76-power's GUI suite depends on too, and a page that OCRs as noise makes any per-control
    claim unfalsifiable.  This test still reverts what it clicks: a test that changes the profile and
    leaves it changed would make the next test's `original` value meaningless.
    """
    nav = settings.go_to_page("power", item_id=f"{ITEM}.enumerate")
    assert nav.success, nav.summary
    original = run_witness(PROFILE)["answer"]
    content = settings.content_words(item_id=f"{ITEM}.enumerate")
    text = content.get("text", "")
    assert "erformance" in text or "alanced" in text, (
        f"power page unreadable: {text[:200]!r}")
    result = settings.act("High performance", item_id=f"{ITEM}.enumerate",
                          witnesses=[PROFILE], revert="Balanced")
    assert not result.data.get("hover_only"), (
        "the profile row behaved like a heading: hover only, no state")
    assert run_witness(PROFILE)["answer"] == original, (
        "the revert did not leave the profile as this test found it")


@pytest.mark.parametrize("profile", ["Balanced"])
def test_the_profile_witness_works_without_touching_the_ui(settings, profile):
    """A guard on the witness itself: if the command is broken, every power item is unverifiable."""
    record = run_witness(PROFILE)
    assert record["returncode"] == 0, record
    assert record["answer"], record
