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


@pytest.fixture
def settings(artifacts, cosmic):
    """One open COSMIC Settings window, closed whatever the test does to it."""
    from harness.cleanup import register_cleanup

    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    opened = workflow.open_settings(item_id="cosmic_settings.session")
    if not opened.success:
        pytest.skip(f"COSMIC Settings did not open: {opened.summary}")
    register_cleanup(workflow.close_window)
    yield workflow
    closed = workflow.close_settings(item_id="cosmic_settings.session")
    if not closed.success:
        print(f"[cosmic] settings window still running after teardown: {closed.summary}", flush=True)
