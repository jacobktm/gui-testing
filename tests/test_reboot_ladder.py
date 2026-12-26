"""How a reboot is asked for, and what happens when it does not take.

These are the parts of the harness that decide whether a machine comes back.  On
2026-12-11 and 2026-12-14 the COSMIC machine was asked for eighteen abrupt
``reboot(2)`` calls and four never brought it back - the panel stayed black for 9,
20, 103 and 3984 minutes until someone forced the power off - while all twelve of
its boots that reached systemd's shutdown sequence were back inside 30 s.  The
ladder and the stall detectors below exist because of that measurement, so this
file pins the behaviour the measurement led to:

* the orderly request goes first, and the abrupt family is a fallback, not the
  opening move;
* a shutdown systemd has already taken over is never issued another reboot - the
  harness used to fire ``reboot(2)`` five seconds into a shutdown that had merely
  not finished, which is the collision that wedged the box;
* whatever reboot is asked for, the kernel is told to make a stall in its device
  shutdown panic instead of hanging forever;
* the journal read the resume wrapper files into the bundle is a fixed set of
  commands, never caller-supplied text;
* a box that is mid-run refuses a second driver's clicks, because a probe running
  beside a suite silently corrupts that suite's verdicts.

Nothing here touches a machine: the sysctl writes go to a temporary tree, the
reboot commands are recorded instead of run, the boot ID is a fake, and the run
marker lives in a temporary directory.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from harness.reboot import helper, recovery, system

#: A run directory for the generated-script builders below: the paths only have to be
#: plausible, because these tests never touch a filesystem outside a temporary tree.
RUN_DIR = Path("/home/tester/gui-testing/artifacts/EXAMPLE-RUN")


class TestSuiteRunningGuard:
    """A box that is mid-suite has to refuse a second driver's clicks.

    Written because of 2026-12-25, when a manual `measure_menu_rows.py` sweep was
    launched against 10.17.91.235 while `./pytest.sh system76-power` was running on it.
    Both drove the same pointer and the sweep switched power profiles while the suite was
    reading them; the suite's verdict table came out looking perfectly normal, and the
    only honest remedy was to discard the run.  The run marker is how a box says "I am
    busy", so the standalone click tools - preflight and the row measurer - ask for it
    before touching the pointer.

    The two directions both matter: a live run must block a probe, and a marker left by a
    dead run or an earlier boot must never block a probe or a first run.
    """

    @pytest.fixture
    def marker_dir(self, monkeypatch, tmp_path):
        """Point the marker at a temporary tree with a known boot id."""
        monkeypatch.setattr(recovery, "state_dir", lambda: tmp_path)
        monkeypatch.setattr(recovery, "current_boot_id", lambda: "boot-a")
        return tmp_path

    def test_no_marker_means_no_run(self, marker_dir):
        assert recovery.suite_is_running() is None

    def test_a_marker_stamped_on_this_boot_blocks(self, marker_dir):
        recovery.mark_run_active(marker_dir / "artifacts" / "run")
        marker = recovery.suite_is_running()
        assert marker is not None, "a live run's marker has to block a second driver"
        assert str(marker_dir) in marker["run_dir"]

    def test_a_marker_from_another_boot_does_not_block(self, marker_dir, monkeypatch):
        """A reboot mid-run leaves the marker; only re-stamping it with the new boot id
        makes it a live run again, and until then it must not block a probe."""
        recovery.mark_run_active(marker_dir / "run")
        monkeypatch.setattr(recovery, "current_boot_id", lambda: "boot-b")
        assert recovery.suite_is_running() is None

    def test_a_stale_marker_does_not_block(self, marker_dir):
        recovery.mark_run_active(marker_dir / "run")
        payload = recovery.run_active_payload()
        payload["updated_epoch"] -= 24 * 3600
        recovery.run_active_path().write_text(json.dumps(payload), encoding="utf-8")
        assert recovery.suite_is_running() is None, "a day-old marker is a dead run"

    def test_a_marker_whose_process_is_gone_does_not_block(self, marker_dir):
        """A run that is killed or crashes leaves its marker; the recorded pid is what says so."""
        proc = subprocess.Popen(["/bin/true"])
        dead_pid = proc.pid
        proc.wait()
        recovery.mark_run_active(marker_dir / "run")
        payload = recovery.run_active_payload()
        payload["pid"] = dead_pid
        recovery.run_active_path().write_text(json.dumps(payload), encoding="utf-8")
        assert recovery.suite_is_running() is None, "a marker whose pid no longer exists is a dead run"

    def test_the_guard_reports_what_it_found(self, marker_dir):
        """Refusing is only useful if the message says who is running and what to do."""
        from harness.reboot.recovery import refuse_if_suite_running

        recovery.mark_run_active(marker_dir / "artifacts" / "20261225T000000Z-abcd")
        with pytest.raises(SystemExit) as raised:
            refuse_if_suite_running("measure_menu_rows")
        message = str(raised.value)
        for needle in ("20261225T000000Z-abcd", "--allow-concurrent", "corrupts"):
            assert needle in message, f"the refusal does not mention {needle!r}: {message}"

    def test_the_guard_lets_a_free_box_through_and_can_be_overridden(self, marker_dir, capsys):
        from harness.reboot.recovery import refuse_if_suite_running

        assert refuse_if_suite_running("measure_menu_rows") is None
        recovery.mark_run_active(marker_dir / "run")
        assert refuse_if_suite_running("measure_menu_rows", allow=True) is None
        assert "WARNING" in capsys.readouterr().out, "--allow-concurrent must still say what it did"


    def test_a_bare_pytest_cannot_arm_the_reboot_machinery(self, tmp_path):
        """End to end, not by reading the source: run pytest the way an operator would type it, and prove nothing was armed.

        This is the mechanism of the ghost run of 2026-12-25 - `pytest tests/ -q` collected the reboot tests, so
        conftest installed autologin and a resume unit, and the next boot replayed 185 tests unattended.  The
        source-level needles above pin the default; this one pins the **consequence**, which is what actually
        matters: no run marker, no resume unit, no bundle.  Everything is redirected into `tmp_path` (HOME and
        the artifacts root), so if the mechanism ever regresses the evidence lands here and the assertion says
        which file appeared, rather than leaving a lab box armed.
        """
        import subprocess
        import sys

        repo = Path(__file__).resolve().parent.parent
        env = dict(os.environ)
        env.update({
            "HOME": str(tmp_path),
            "GUI_TESTING_ARTIFACTS": str(tmp_path / "artifacts"),
            "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
            "XDG_CONFIG_HOME": str(tmp_path / ".config"),
            "XDG_STATE_HOME": str(tmp_path / ".local" / "state"),
            "XDG_DATA_HOME": str(tmp_path / ".local" / "share"),
        })
        env.pop("RUN_DESTRUCTIVE_TESTS", None)
        env.pop("GUI_TESTING_RESUMED", None)
        env.pop("GUI_TESTING_RUN_DIR", None)
        (tmp_path / "runtime").mkdir()

        result = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/test_run_report.py", "-q",
             "-p", "no:cacheprovider", "--no-header"],
            cwd=str(repo), env=env, capture_output=True, text=True, timeout=600,
        )
        assert result.returncode == 0, (
            f"the bare invocation should still run its own tests (it is a unit-test file): "
            f"rc={result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-2000:]}")

        marker = tmp_path / ".local" / "share" / "gui-testing" / "run-active"
        assert not marker.exists(), (
            f"a bare `pytest` armed a run marker at {marker}: the destructive/reboot gate has opened again. "
            f"stdout:\n{result.stdout[-1500:]}")
        units = list((tmp_path / ".config" / "systemd" / "user").glob("*gui-testing*")) if (
            tmp_path / ".config" / "systemd" / "user").is_dir() else []
        assert not units, f"a bare `pytest` installed a resume unit: {units}"
        bundles = sorted(p.name for p in (tmp_path / "artifacts").glob("20*")) if (
            tmp_path / "artifacts").is_dir() else []
        assert not bundles, (
            f"a bare `pytest` created run bundle(s) {bundles}; a file under tests/ is not a run, and a bundle "
            "is what the busy-checks and the boot-time recovery unit read as one")


class TestProcessLiveness:
    """/proc says a pid exists; that is not the same question as "can it still do work".

    A zombie has exited and is only waiting to be reaped, and it keeps both its
    `/proc/<pid>` entry and its command line.  On 2026-12-25 a replayed run on
    10.17.90.120 kept refusing to let the box be armed for an hour after it had written its
    own report, so both liveness checks - the marker's pid and the arming script's
    `pgrep` - have to exclude the defunct states.
    """

    def test_the_running_test_process_is_live(self):
        state = recovery._process_state(os.getpid())
        assert state is not None and state not in ("Z", "X")
        assert recovery._process_is_live(os.getpid()) is True

    def test_a_reaped_child_is_not_live(self):
        child = subprocess.Popen(["/bin/true"])
        pid = child.pid
        child.wait()
        assert recovery._process_is_live(pid) is False

    def test_an_unreaped_child_is_defunct_and_not_live(self):
        """A real zombie, made by not reaping: the state check is what sees it."""
        child = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
        state = None
        for _ in range(40):
            state = recovery._process_state(child.pid)
            if state == "Z":
                break
            time.sleep(0.05)
        try:
            assert state == "Z", f"never saw the zombie state (last state {state!r})"
            assert recovery._process_is_live(child.pid) is False, "a zombie must not block arming"
        finally:
            child.wait()

    def test_a_comm_containing_a_paren_does_not_move_the_state_field(self):
        """Field 1 is `(name)` and a name can contain `)`; the state follows the last one."""
        sample = "4242 (weird (name) pid) S 1 4242 4242 0 -1 4194304 100"
        close = sample.rfind(")")
        assert sample[close + 1:].split()[0] == "S"
        assert recovery._process_state(999999) is None, "a pid that does not exist has no state"


class TestDestructiveTestsAreOptIn:
    """Reboot and destructive tests never run unless an entry point asked for them.

    This invariant was broken today, expensively.  `RUN_DESTRUCTIVE_TESTS` defaulted to
    `1`, and the comment above the check said the opposite ("avoid running destructive
    tests by default").  So a harness self-test invocation - `pytest tests/ -q`, typed
    because the files under `tests/` read like unit tests - collected
    `test_brightness_preserved_across_reboot` and the switchable-graphics transitions,
    conftest armed autologin and a resume unit for them, and the **next boot replayed all
    185 collected tests**: GPU transitions and reboots, unattended, for 40 minutes, on a
    box the operator believed was idle.  The default is now `0`; `pytest.sh` exports `1`,
    and the resume wrapper exports `1` because a resumed run is by definition a
    `pytest.sh` run continuing.
    """

    def test_conftest_defaults_to_not_running_them(self):
        source = Path(__file__).resolve().parent.parent.joinpath("conftest.py").read_text()
        assert 'os.environ.get("RUN_DESTRUCTIVE_TESTS", "0")' in source, (
            "the destructive-test gate must default off: only an entry point that arms the "
            "recovery unit, the resume budget and the busy-checks may turn it on"
        )

    def test_the_entry_point_turns_them_on(self):
        script = Path(__file__).resolve().parent.parent.joinpath("pytest.sh").read_text()
        assert 'RUN_DESTRUCTIVE_TESTS="${RUN_DESTRUCTIVE_TESTS:-1}"' in script, (
            "pytest.sh must opt in explicitly, or a real run would skip its own reboot tests"
        )

    def test_a_resumed_run_keeps_them_on(self):
        from harness.reboot.autostart import build_resume_script

        script = build_resume_script(
            RUN_DIR,
            pytest_args=["tests/system76-power"],
            workdir=Path("/home/tester/gui-testing"),
            python="/home/tester/gui-testing/.venv/bin/python3",
            username="tester",
            max_attempts=33,
        )
        assert "export RUN_DESTRUCTIVE_TESTS=1" in script, (
            "the resume wrapper does not inherit pytest.sh's environment; without this a "
            "resumed run would skip the very reboot tests it was resumed for"
        )

    def test_the_skip_reason_names_the_entry_point(self):
        source = Path(__file__).resolve().parent.parent.joinpath("conftest.py").read_text()
        assert "./pytest.sh" in source.split("RUN_DESTRUCTIVE_TESTS")[1][:600], (
            "a skipped reboot test has to say how to run it for real, or the next person "
            "types the same bare pytest command"
        )


@pytest.fixture
def fake_sysctl(monkeypatch):
    """Point the helper's sysctl paths at a writable copy of the relevant knobs."""
    root = Path(tempfile.mkdtemp(prefix="gui-testing-sysctl-"))
    defaults = {
        "kernel.panic": "0",
        "kernel.panic_on_oops": "0",
        "kernel.softlockup_panic": "0",
        "kernel.hardlockup_panic": "0",
        "kernel.nmi_watchdog": "0",
        "kernel.hung_task_timeout_secs": "120",
        "kernel.hung_task_panic": "0",
        "kernel.printk": "4\t4\t1\t7",
    }
    for name, value in defaults.items():
        path = root / Path(*name.split("."))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value + "\n", encoding="utf-8")
    monkeypatch.setattr(helper, "_sysctl_path",
                        lambda name: root / Path(*name.split(".")))
    return root


class TestRebootLadder:
    def test_orderly_request_is_issued_first(self, monkeypatch):
        """A box that just changed GPU mode is rebooted the way it can survive."""
        monkeypatch.delenv(system.REBOOT_METHOD_ENV, raising=False)
        chain = system.reboot_chain()
        assert chain, "no reboot commands at all"
        assert system.is_orderly_request(chain[0]), (
            f"the ladder opens with an abrupt request: {chain[0]}"
        )

    def test_method_override_restores_the_old_order(self, monkeypatch):
        """Pop!_OS 22.04 passed 53/53 on the abrupt-first order; keep it reachable."""
        monkeypatch.setenv(system.REBOOT_METHOD_ENV, "raw")
        assert system.reboot_method() == "raw"
        assert not system.is_orderly_request(system.reboot_chain()[0])
        monkeypatch.setenv(system.REBOOT_METHOD_ENV, "whatever")
        assert system.reboot_method() == "orderly", "a typo must not silently change the reboot kind"

    @pytest.mark.parametrize(
        "cmd,orderly",
        [
            (["sudo", "-n", "/usr/local/libexec/gui-testing-privileged", "reboot-graceful"], True),
            (["systemctl", "reboot"], True),
            (["reboot"], True),
            (["sudo", "-n", "/usr/local/libexec/gui-testing-privileged", "reboot"], False),
            (["systemctl", "reboot", "--force"], False),
            (["reboot", "-f"], False),
        ],
    )
    def test_commands_are_classified_by_what_they_actually_do(self, cmd, orderly, monkeypatch):
        """A misclassified command gets the wrong confirmation window."""
        monkeypatch.setattr(system, "HELPER_PATH", Path("/usr/local/libexec/gui-testing-privileged"))
        assert system.is_orderly_request(cmd) is orderly

    def test_an_in_flight_shutdown_is_never_issued_another_reboot(self, monkeypatch, tmp_path):
        """The collision that stalled four boots: reboot(2) underneath a running shutdown.

        Simulated: the orderly request is accepted, systemd takes the shutdown over,
        and the boot ID has not changed when the first window closes.  The ladder
        must wait, and must not reach the abrupt verbs.
        """
        scheduled = tmp_path / "scheduled"
        monkeypatch.setattr(system, "SHUTDOWN_SCHEDULED_PATH", scheduled)
        monkeypatch.setattr(system, "ORDERLY_CONFIRM_SECS", 0.2)
        monkeypatch.setattr(system, "FORCE_CONFIRM_SECS", 0.1)
        monkeypatch.setattr(system, "SHUTDOWN_WAIT_SECS", 0.3)

        issued: list[list[str]] = []
        sysrq: list[str] = []

        def fake_run(cmd, timeout=30.0):
            issued.append(list(cmd))
            scheduled.touch()

            class Accepted:
                returncode = 0
                stderr = ""
                stdout = ""

            return Accepted()

        monkeypatch.setattr(system, "_run", fake_run)
        monkeypatch.setattr(system, "_current_boot_id", lambda: "boot-1")
        monkeypatch.setattr(system, "_prepare_markers",
                            lambda run_dir: {"boot_id_before": "boot-1", "persistent_marker": None})
        monkeypatch.setattr(system, "autologin_armed", lambda: (True, "armed"))
        monkeypatch.setattr(system, "priv_sysrq", lambda value, **kw: sysrq.append(value) or True)

        assert system.reboot(None, require_session=True) is False, (
            "a machine that never restarted must not be reported as rebooted"
        )
        assert issued == [["sudo", "-n", str(system.HELPER_PATH), "reboot-graceful"]], (
            f"the ladder issued more commands after systemd took the shutdown over: {issued}"
        )
        assert sysrq == ["1", "b"], (
            "a stalled shutdown still needs the one lever that cannot collide with it (SysRq b)"
        )

    def test_escalation_still_reaches_the_abrupt_verbs(self, monkeypatch, tmp_path):
        """A box that ignores systemctl must still come back on the raw path."""
        monkeypatch.setattr(system, "SHUTDOWN_SCHEDULED_PATH", tmp_path / "scheduled")
        monkeypatch.setattr(system, "ORDERLY_CONFIRM_SECS", 0.05)
        monkeypatch.setattr(system, "FORCE_CONFIRM_SECS", 0.05)
        monkeypatch.setattr(system, "SHUTDOWN_WAIT_SECS", 0.05)

        issued: list[list[str]] = []
        sysrq: list[str] = []

        def fake_run(cmd, timeout=30.0):
            issued.append(list(cmd))

            class Refused:
                returncode = 1
                stderr = "no polkit"
                stdout = ""

            return Refused()

        monkeypatch.setattr(system, "_run", fake_run)
        monkeypatch.setattr(system, "_current_boot_id", lambda: "boot-1")
        monkeypatch.setattr(system, "_prepare_markers",
                            lambda run_dir: {"boot_id_before": "boot-1", "persistent_marker": None})
        monkeypatch.setattr(system, "autologin_armed", lambda: (True, "armed"))
        monkeypatch.setattr(system, "priv_sysrq", lambda value, **kw: sysrq.append(value) or True)

        assert system.reboot(None, require_session=True) is False
        raw = [c for c in issued if str(system.HELPER_PATH) in c and c[-1] == "reboot"]
        assert raw, "the kernel reboot(2) fallback disappeared from the ladder"
        assert "b" in sysrq, "SysRq b is still the last resort"


class TestStallDetectors:
    def test_a_stall_in_the_kernel_shutdown_path_panics(self, fake_sysctl):
        """The default box is configured to hang silently: a stall must become a panic."""
        notes = helper.arm_reboot_stall_detectors()
        assert (fake_sysctl / "kernel/hung_task_panic").read_text().strip() == "1", (
            f"a wedged task in the shutdown path would still only print a warning: {notes}"
        )
        assert (fake_sysctl / "kernel/panic").read_text().strip() != "0", (
            "a panic on this box would sit at the panic screen forever"
        )
        # `quiet splash loglevel=0` is why nobody at the panel ever saw anything.
        assert (fake_sysctl / "kernel/printk").read_text().strip() == helper.REBOOT_STALL_SYSCTLS["kernel.printk"]

    def test_an_operators_panic_choice_is_respected(self, fake_sysctl):
        """Only the distro default of 0 is replaced; -1 means 'keep it up for me'."""
        (fake_sysctl / "kernel/panic").write_text("-1\n", encoding="utf-8")
        helper.arm_reboot_stall_detectors()
        assert (fake_sysctl / "kernel/panic").read_text().strip() == "-1"

    def test_a_disabled_blocked_task_detector_gets_a_timeout(self, fake_sysctl):
        (fake_sysctl / "kernel/hung_task_timeout_secs").write_text("0\n", encoding="utf-8")
        helper.arm_reboot_stall_detectors()
        assert (fake_sysctl / "kernel/hung_task_timeout_secs").read_text().strip() == helper.REBOOT_STALL_TASK_TIMEOUT


class TestBootLog:
    """The resume wrapper reads the previous boot through these fixed views."""

    @pytest.fixture
    def recorder(self, monkeypatch):
        ran: list[list[str]] = []

        class Completed:
            returncode = 0
            stdout = "fake journal"
            stderr = ""

        def fake_run(args, **kwargs):
            ran.append(list(args))
            return Completed()

        monkeypatch.setattr(helper.subprocess, "run", fake_run)
        return ran

    @pytest.mark.parametrize(
        "view,required",
        [
            ("list", ["journalctl", "--list-boots"]),
            ("previous", ["journalctl", "-b", "-1"]),
            ("previous-kernel", ["journalctl", "-b", "-1", "-k"]),
            ("pstore", ["/sys/fs/pstore", "/var/lib/systemd/pstore"]),
        ],
    )
    def test_each_view_names_its_own_fixed_command(self, view, required, recorder):
        rc, _ = helper.dispatch("boot-log", [view])
        assert rc == 0
        joined = " ".join(recorder[-1]) if recorder else ""
        for part in required:
            assert part in joined, f"boot-log {view} ran {joined!r}"

    def test_an_unknown_view_is_refused_and_never_reaches_a_command(self, recorder):
        rc, message = helper.dispatch("boot-log", ["--output=json; rm -rf /"])
        assert rc == 2
        assert "expects one of" in message
        assert not any("rm -rf" in " ".join(cmd) for cmd in recorder), (
            "caller text reached a command line"
        )

    def test_every_declared_view_is_dispatched(self, recorder):
        """A view added to the table without being reachable is a silent gap."""
        for view in helper.BOOT_LOG_COMMANDS:
            rc, _ = helper.dispatch("boot-log", [view])
            assert rc == 0, f"boot-log view {view!r} is declared but not dispatchable"

    def test_the_helper_cli_admits_boot_log(self, recorder, capsys):
        """The resume wrapper calls `$HELPER boot-log <view>` through sudo.

        That goes through :data:`helper.SERVER_ACTIONS`, not straight to
        :func:`helper.dispatch`: a verb left out of that tuple is rejected by the
        CLI while every unit test of the handler still passes.
        """
        from harness.reboot.__main__ import main as cli_main

        assert "boot-log" in helper.SERVER_ACTIONS, "the CLI will not admit the verb"
        rc = cli_main(["boot-log", "previous"])
        assert rc == 0, f"helper CLI refused boot-log: {capsys.readouterr().err!r}"
        assert any("journalctl" in " ".join(cmd) for cmd in recorder)
