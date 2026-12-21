"""Two diagnostics that were unbounded until a 26.04 run showed what that costs.

Runs offline, on any machine: no display, no dotool binary, no root.  The two things under
test are a process wait that had no deadline and a restart outcome that could not see a
queued systemd job.

Why these exist:

* ``_finish`` - on a Pop!_OS 26.04 run a dotool left over from a brightness step stayed alive
  for 15 minutes with its stdin pipe open and its CPU time frozen, while pytest waited on it
  and the bundle recorded nothing at all.
* ``systemd_job_queue`` - after a ``systemctl restart`` of the power daemon timed out there,
  ``systemctl list-jobs`` showed the daemon, the harness's own ``gui-testing-dm-restore``
  unit and ``cosmic-greeter`` all queued.  No unit property shows that, and without it the
  symptom is "every poll returns quickly and nothing ever settles".
"""
import subprocess
import sys
import time

from handlers.system76_power import system76_power as s76
from harness.dotool import dotool

# Copied from the 26.04 box, verbatim except for column spacing and one extra row that must
# not be reported (it is not one of the units a run cares about).
MEASURED_JOBS = """13553 com.system76.PowerDaemon.service   start   running
14498 gui-testing-dm-restore.service     start   running
14652 cosmic-greeter.service             start   waiting
14808 gpu-manager.service                start   running
15000 bolt.service                       stop    running
"""


def test_a_process_that_exits_at_eof_is_reaped_normally():
    proc = subprocess.Popen(["cat"], stdin=subprocess.PIPE, text=True)
    proc.stdin.write("mouseto 0.5 0.5\n")
    assert dotool._finish(proc) == 0
    assert proc.poll() == 0


def test_a_process_that_ignores_stdin_close_is_killed_and_reaped():
    # A stand-in for a dotool stuck in a driver call: closing stdin does not end it, so the
    # only correct behaviour is to stop waiting and kill it.
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                            stdin=subprocess.PIPE, text=True)
    started = time.time()
    status = dotool._finish(proc, timeout=1.0)
    elapsed = time.time() - started
    assert elapsed < 5, f"_finish waited {elapsed:.1f}s for a process that never exits"
    assert proc.poll() is not None, "the process was left running"
    assert status is not None


def test_a_closed_stdin_does_not_raise():
    proc = subprocess.Popen(["cat"], stdin=subprocess.PIPE, text=True)
    proc.stdin.close()
    dotool._finish(proc)          # second close, on an already-closed pipe
    assert proc.poll() is not None


def _jobs_output(*_args, **_kwargs):
    return subprocess.CompletedProcess(["systemctl", "list-jobs"], 0, MEASURED_JOBS, "")


def test_the_measured_pileup_is_reported_row_by_row(monkeypatch):
    monkeypatch.setattr(s76.subprocess, "run", _jobs_output)
    rows = s76.systemd_job_queue()
    assert [row["unit"] for row in rows] == [
        "com.system76.PowerDaemon.service",
        "gui-testing-dm-restore.service",
        "cosmic-greeter.service",
        "gpu-manager.service",
    ], "an unrelated unit leaked into the evidence, or a relevant one was dropped"
    assert rows[0]["job"] == "13553" and rows[0]["type"] == "start"
    assert rows[2]["state"] == "waiting", "the queued-behind state is the whole point"


def test_nothing_queued_is_an_empty_answer_not_an_error(monkeypatch):
    monkeypatch.setattr(s76.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(["systemctl"], 0, "", ""))
    assert s76.systemd_job_queue() == []


def test_a_systemctl_that_cannot_run_still_only_returns_evidence(monkeypatch):
    def boom(*_args, **_kwargs):
        raise OSError("systemctl unavailable")

    monkeypatch.setattr(s76.subprocess, "run", boom)
    assert s76.systemd_job_queue() == []
