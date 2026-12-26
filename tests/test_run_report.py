"""What a run's report is allowed to claim, and what it must separate from what.

Harness self-tests: no desktop, no run directory outside `tmp_path`.  They exist because of the focused 26.04
run of 2026-12-26 (`./pytest.sh cosmic-settings -k "top_panel_clock or seconds_appear_in_the_top_panel or
amplification"`, bundle `20261226T052609Z-3978a9`), which ran four items cleanly and then reported:

    passed: 4
    not_run: 29
    total: 33
    Run status: unknown

Those 29 items were not un-run work.  The command line asked for a subset, and pytest deselected the rest at
collection time.  But `not_run` is the truncation signal - it is how a run cut short by a boot that never came
back is supposed to be spotted, which is exactly why it is also what makes a run non-passing (`_derive_status`
reads it as STATUS_UNKNOWN).  A focused run that cannot be told apart from a truncated one makes the one number
that matters - "nothing that was asked for failed to run" - useless in exactly the runs where someone is looking
at it closely.

So: the selection that will execute is what gets recorded, and a caller's filter is named as its own thing.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from conftest import pytest_collection_finish
from harness.artifacts.store import RunArtifacts
from harness.report.writer import ReportWriter


def _fake_session(collected: list[str], selected: list[str]):
    """A session whose collection finished with `selected`, the rest deselected by a filter.

    `option.collectonly` is True so the hook returns after recording: what is under test here is the
    selection bookkeeping, not the autologin and resume-budget code that follows it.
    """
    config = SimpleNamespace(
        option=SimpleNamespace(collectonly=True),
        _gui_collected_nodeids=list(collected),
        _gui_deselected_nodeids=[],
    )
    items = [SimpleNamespace(nodeid=nodeid) for nodeid in selected]
    return SimpleNamespace(config=config, items=items)


class TestTheRunAnnouncesItsOwnDirectory:
    """So a caller never has to guess the bundle from "the newest directory"."""

    def test_conftest_prints_the_run_dir_when_it_creates_one(self):
        source = Path(__file__).resolve().parent.parent.joinpath("conftest.py").read_text()
        assert 'print(f"GUI testing: RUN_DIR={run.run_dir}"' in source, (
            "the bundle's path has to be in the log in a greppable form: `ls -1dt | head -1` reads the PREVIOUS "
            "run's bundle when this one never created one, and on 2026-12-26 that made a refused run look like "
            "it had reported `passed: 4, not_run: 29`")

    def test_the_announcement_is_flushed(self):
        """A line that sits in a buffer when the caller is tailing a log is not an announcement."""
        source = Path(__file__).resolve().parent.parent.joinpath("conftest.py").read_text()
        line = next(line for line in source.splitlines() if 'RUN_DIR=' in line)
        assert "flush=True" in line, line


class TestSelectionIsWhatGetsRecorded:
    def test_a_filter_is_recorded_apart_from_the_shortfall(self):
        collected = ["tests/cosmic-settings/test_a.py::one", "tests/cosmic-settings/test_a.py::two",
                     "tests/cosmic-settings/test_b.py::three"]
        session = _fake_session(collected, selected=collected[:2])

        pytest_collection_finish(session)

        assert session.config._gui_collected_nodeids == collected[:2], (
            "what the report calls 'collected' has to be what will actually execute, or every item a `-k` "
            "filter removed shows up as a test that never ran")
        assert session.config._gui_deselected_nodeids == collected[2:]

    def test_a_run_that_wanted_everything_records_no_deselections(self):
        collected = ["tests/cosmic-settings/test_a.py::one", "tests/cosmic-settings/test_b.py::two"]
        session = _fake_session(collected, selected=collected)

        pytest_collection_finish(session)

        assert session.config._gui_deselected_nodeids == [], (
            "a whole-suite run must not gain a deselection line: `not_run: 0` is its claim, and this is the "
            "case that has to stay exactly as readable as it was")


class TestReportText:
    @staticmethod
    def _run(tmp_path: Path, *, results: dict[str, str], not_run: list[str], deselected: list[str]):
        run = RunArtifacts.create(tmp_path, run_id="report-selection-1")
        run.manifest.metadata["pytest_results"] = results
        run.manifest.metadata["pytest_not_run"] = not_run
        run.manifest.metadata["pytest_deselected"] = deselected
        summary = {"passed": sum(1 for v in results.values() if v == "passed"),
                   "not_run": len(not_run), "deselected": len(deselected),
                   "total": len(results) + len(not_run)}
        run.finalize(status="passed" if not not_run else "unknown", summary=summary)
        return run

    def test_a_focused_run_says_what_was_left_out_and_why(self, tmp_path):
        run = self._run(
            tmp_path,
            results={"tests/cosmic-settings/test_time_format.py::clock": "passed"},
            not_run=[],
            deselected=[f"tests/cosmic-settings/test_x.py::item{i}" for i in range(29)],
        )
        text = Path(ReportWriter(run).write_text()).read_text()

        assert "not_run: 0" in text
        assert "deselected: 29" in text
        assert "not counted as not_run" in text, (
            "the number alone repeats the misreading: a reader has to be told which of the two counts is the "
            "bad one")
        assert "[NOT RUN]" not in text, (
            "deselected items must not be listed under the heading that means 'this run was cut short'")

    def test_a_truncated_run_still_says_so(self, tmp_path):
        """The other side of the same line: separating deselects must not hide a real hole."""
        run = self._run(
            tmp_path,
            results={"tests/system76-power/test_graphics.py::pre": "passed"},
            not_run=["tests/system76-power/test_graphics.py::post_reboot"],
            deselected=["tests/cosmic-settings/test_x.py::unrelated"],
        )
        text = Path(ReportWriter(run).write_text()).read_text()

        assert "not_run: 1" in text
        assert "[NOT RUN] tests/system76-power/test_graphics.py::post_reboot" in text
        assert run.manifest.status == "unknown", (
            "an item that was selected and never reached a verdict keeps the run non-passing, no matter how "
            "many items the caller filtered out")

    def test_a_whole_suite_run_gains_no_new_line(self, tmp_path):
        run = self._run(tmp_path, results={"tests/system76-power/test_profile.py::get": "passed"},
                        not_run=[], deselected=[])
        text = Path(ReportWriter(run).write_text()).read_text()

        assert "deselected" not in text, (
            "the line exists to explain a filter; printing it for a whole-suite run would make the cleanest "
            "reports in the record look like they had a caveat")
