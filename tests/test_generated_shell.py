"""Parse every shell script the harness generates, without running any of it.

Two of the harness's moving parts are not Python: the boot-time recovery script and
the resume wrapper a systemd unit runs.  Both are built by f-strings, so a brace
that should have been doubled does not fail at import - it fails when the script is
generated, which on a test machine is during `--setup-only`, or at the boot that was
supposed to resume a run.  One of those reached main on 2026-12-14: a
`${PSTORE:-(empty)}` inside the recovery script's f-string became a Python field,
`build_recover_script()` raised `NameError`, and the pushed tree could not arm a
machine at all.  `py_compile` cannot see that, because the expression is perfectly
valid inside the string literal.

So build them here and let `sh -n` parse the result.  Nothing is executed and no
machine state is touched: `sh -n` reads the script and stops.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

RUN_DIR = Path("/home/tester/gui-testing/artifacts/EXAMPLE-RUN")


def _parse_only(script: str, label: str) -> None:
    """`sh -n <file>`: parse the script, never run it."""
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no /bin/sh on this system")
    with tempfile.TemporaryDirectory(prefix="gui-testing-shell-check-") as tmp:
        path = Path(tmp) / f"{label}.sh"
        path.write_text(script, encoding="utf-8")
        result = subprocess.run([sh, "-n", str(path)], capture_output=True, text=True)
    assert result.returncode == 0, f"{label}: sh -n said: {result.stderr.strip()}"


def _no_stray_fields(script: str, label: str) -> None:
    """Every `{NAME}` template must have been substituted.

    A leftover placeholder is valid shell and fails later, far away: a glob
    containing `{RUN_ACTIVE_NAME}` matches nothing, so the recovery unit concludes
    no run is alive and tears down a live run's setup.
    """
    # `(?<!\$)` keeps shell's own `${VAR}` expansions out of this: they are the
    # script's runtime variables, not template fields left behind.
    stray = sorted({m for m in re.findall(r"(?<!\$)\{([A-Z][A-Z0-9_]*)\}", script)})
    assert not stray, f"{label}: unsubstituted template fields: {stray}"


class TestGeneratedShell:
    def test_recover_script_parses(self):
        from harness.reboot.recovery import build_recover_script

        script = build_recover_script()
        _parse_only(script, "recover")
        _no_stray_fields(script, "recover")
        # Present and parseable is not enough: these are the parts a stranded run
        # is explained by.  If one goes missing, a bundle stops mid-item again with
        # nothing naming the reason.
        for needle in ("run-active", "ABORTED-no-live-run.txt", "pstore",
                       "silent for"):
            assert needle in script, f"recovery script no longer mentions {needle!r}"
        # The note has to carry the machine's own account of the boot that ended:
        # on 2026-12-11 that account existed only in a journal nobody looked at for
        # three days, and reading it afterwards took an SSH session and an hour.
        for needle in ("journalctl -b -1", "last 15 records of the boot that ended"):
            assert needle in script, f"recovery script no longer reads the previous boot ({needle!r})"

    def test_recover_script_arguments_take_effect(self):
        """The thresholds are parameters; prove the generated text follows them."""
        from harness.reboot.recovery import build_recover_script

        default = build_recover_script()
        custom = build_recover_script(max_age_min=7, resume_grace_sec=91)
        assert custom != default, "build_recover_script ignores its arguments"
        assert "GUI_TESTING_RECOVER_MAX_AGE_MIN:-7}" in custom
        assert "GUI_TESTING_RECOVER_GRACE_SEC:-91}" in custom
        _parse_only(custom, "recover-custom")

    def test_resume_script_parses(self):
        from harness.reboot.autostart import build_resume_script

        script = build_resume_script(
            RUN_DIR,
            pytest_args=["tests/system76-power"],
            workdir=Path("/home/tester/gui-testing"),
            python="/home/tester/gui-testing/.venv/bin/python3",
            username="tester",
            max_attempts=33,
        )
        _parse_only(script, "resume")
        _no_stray_fields(script, "resume")
        for needle in ("resume/outage.txt", "GUI_TESTING_RESUME_RUN", "-m pytest",
                       "run-active", "reboot-marker", "no test is waiting on this boot"):
            assert needle in script, f"resume wrapper no longer contains {needle!r}"
        # The reboot-marker test is what keeps a finished run's unit from replaying it.
        # On 2026-12-25 a stale resume unit on 10.17.90.120 re-ran a completed bundle, and
        # the replay stamped a run marker that then blocked the next suite from starting.
        guard_at = script.index("no test is waiting on this boot")
        resume_at = script.index("=== Resuming pytest run")
        assert guard_at < resume_at, "the stale-unit guard has to run before pytest is started"
        # A resumed run also files the previous boot's journal in the bundle, read
        # through the helper because this box's journal needs root for that.  Without
        # it, the difference between "the kernel stalled in device shutdown" and
        # "something else froze first" has to be reconstructed by hand.
        for needle in ("resume/previous-boot.txt", "boot-log"):
            assert needle in script, f"resume wrapper no longer captures the previous boot ({needle!r})"

    def test_resume_script_quotes_a_run_dir_with_spaces(self):
        from harness.reboot.autostart import build_resume_script

        script = build_resume_script(
            Path("/home/tester/artifacts/weird name"),
            pytest_args=["tests/system76-power"],
            username="tester",
        )
        _parse_only(script, "resume-spaces")
