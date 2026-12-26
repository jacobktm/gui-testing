"""Fixtures shared by the COSMIC Settings checklist tests.

Two things happen here, and both are decisions the individual tests should not have to repeat:

* **Capability skip.** `harness.cosmic.capability.cosmic_capability()` answers whether this box can
  run the suite at all - COSMIC session, reachable compositor, `cosmic-settings`/`cosmic-randr`/
  `tesseract` present.  A box that cannot run it reports a skip with the reason, which the report
  prints in its `Skipped:` section; that is different from `not_run`, and different from a pass.
  Measured 2026-12-21: 10.17.90.167 (22.04, GNOME/X11) has no COSMIC at all, so its whole suite must
  be a skip rather than forty tests that click nothing.
* **One window per module.** A leftover settings window corrupts the launch's changed-region check -
  the region becomes the union of two windows - so the fixture closes anything already open, opens
  its own, and closes it afterwards.
"""
from __future__ import annotations

import pytest

from harness.cosmic.capability import cosmic_capability
from workflows.cosmic_settings import CosmicSettingsWorkflow


@pytest.fixture(scope="module")
def cosmic(pytestconfig):
    """A COSMIC Settings window on a box that can run the suite, or a skip."""
    report = cosmic_capability()
    if not report["ok"]:
        pytest.skip(f"box cannot run the COSMIC Settings suite: {report['reason']}")
    yield report


#: nodeids whose test failed or skipped, recorded by the hook below so the fixture can decide whether the
#: working frames are worth keeping
_problem_outcomes: dict[str, list[str]] = {}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Remember failed and skipped phases.

    Working frames stay in scratch for a passing test - one panel item archived 54 files when every capture
    was kept, almost all of them crops of the same strip.  A failure or a precondition skip is the opposite
    case: the frames that led there are the whole point of the run, so the fixture flushes them into the
    bundle for exactly those outcomes.
    """
    outcome = yield
    report = outcome.get_result()
    if report.outcome in ("failed", "skipped"):
        _problem_outcomes.setdefault(item.nodeid, []).append(f"{report.when}:{report.outcome}")


@pytest.fixture
def settings(artifacts, cosmic, request):
    """One open COSMIC Settings window, closed whatever the test does to it."""
    from harness.cleanup import register_cleanup

    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    opened = workflow.open_settings(item_id="cosmic_settings.session")
    if not opened.success:
        pytest.skip(f"COSMIC Settings did not open: {opened.summary}")
    if "not on" in opened.summary:
        # Which output the compositor opened the window on is not the harness's decision, and on a two-output box
        # it decides how legible the page is: six items skipped on 24.04 (bundle 20261226T015444Z-ad7887) over a
        # window placed on the scale-1 output.  Saying so here means a later skip's cause is in the log next to
        # the launch, not only in that item's message.
        print(f"[cosmic] WARNING: {opened.summary}", flush=True)
    register_cleanup(workflow.close_window)
    yield workflow
    closed = workflow.close_settings(item_id="cosmic_settings.session")
    if not closed.success:
        print(f"[cosmic] settings window still running after teardown: {closed.summary}", flush=True)
    problems = _problem_outcomes.get(request.node.nodeid)
    if problems:
        workflow.flush_working("failed-" + "-".join(problems))


# --------------------------------------------------------------------------- the Sound page
#: the page key, not the sidebar word: `go_to_page` is answered by
# `~/.local/state/cosmic/com.system76.CosmicSettings/v1/active_page`, which reads `sound`
SOUND_PAGE = "sound"


@pytest.fixture
def sound_page(settings):
    """The Sound page, reached by its page key, before anything aims at it.

    Shared by the Sound tests so that "how this page is reached" is stated once, and so a failure to reach it is
    the same skip in every one of them.
    """
    nav = settings.go_to_page(SOUND_PAGE, item_id="setup.sound_page")
    if not nav.success:
        pytest.skip(f"Sound page unreachable: {nav.summary}")
    return nav


# --------------------------------------------------------------------------- auto-hide starting state
PANEL_AUTOHIDE = "com.system76.CosmicPanel.Panel/v1/autohide"
DOCK_AUTOHIDE = "com.system76.CosmicPanel.Dock/v1/autohide"
#: auto-hide **off**: the panel and dock are always drawn.  This is the default, and the state the panel and
#: dock items have to start from - the setting also decides where the compositor places a tiled or maximized
#: window, measured on 10.17.90.120 as `[1925, 38, 1911, 1090]` below the panel when off against
#: `[1925, 6, 1912, 1122]` inside its rows when on, so inheriting the other state silently changes what the
#: next run measures.  An earlier version of this suite restored `OnOverlap` instead, which is not the
#: default and left both lab boxes with auto-hide on.
AUTOHIDE_OFF = "Never"


@pytest.fixture
def autohide_off(settings):
    """Both auto-hide switches off before an auto-hide item runs, and off again afterwards.

    It reports what it found and what it changed, and its teardown only ever moves the switches back to off:
    a test that leaves one on is visible in the log rather than inherited by the next box's run.
    """
    from harness.cosmic.state import CONFIG_ROOT, STATE_ROOT, read_config_value

    switches = (("Panel", "Automatically hide panel", PANEL_AUTOHIDE),
                ("Dock", "Automatically dock hide", DOCK_AUTOHIDE))

    def settle(subpage: str, label: str, key: str) -> None:
        if read_config_value(CONFIG_ROOT, key) == AUTOHIDE_OFF:
            return
        if not settings.go_to_page("desktop", item_id=f"setup.autohide.{subpage.lower()}").success:
            print(f"[cosmic] WARNING: cannot reach the Desktop page to reset {key}", flush=True)
            return
        if not settings.open_subpage(subpage, item_id=f"setup.autohide.{subpage.lower()}").success:
            print(f"[cosmic] WARNING: cannot open the {subpage} page to reset {key}", flush=True)
            return
        for attempt in range(3):
            if read_config_value(CONFIG_ROOT, key) == AUTOHIDE_OFF:
                break
            settings.act(label, item_id=f"setup.autohide.{subpage.lower()}-{attempt}",
                         config_roots=(CONFIG_ROOT, STATE_ROOT))
        print(f"[cosmic] reset {key} to {read_config_value(CONFIG_ROOT, key)!r}", flush=True)

    found = {key: read_config_value(CONFIG_ROOT, key) for _, _, key in switches}
    print(f"[cosmic] auto-hide values at start: {found}", flush=True)
    for subpage, label, key in switches:
        settle(subpage, label, key)
    yield found
    for subpage, label, key in switches:
        settle(subpage, label, key)
        now = read_config_value(CONFIG_ROOT, key)
        if now != AUTOHIDE_OFF:
            print(f"[cosmic] WARNING: {key} left as {now!r}, expected {AUTOHIDE_OFF!r}", flush=True)

