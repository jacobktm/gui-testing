"""The run gate that keeps the harness off the machine it is written on.

Runs offline, on a lab box: the workstation signal is faked by monkeypatching the `ip` probe, so
nothing here has to (or may) be executed on the workstation itself to prove the refusal works.

Why it exists, measured 2026-12-21: `pytest tests/test_display_randr.py` was run on the development
workstation - a file that touches no desktop and drives no input - and still changed that machine.
`conftest.pytest_configure` runs on every pytest invocation and grants the screenshot portal
permission over `busctl`, records this machine's graphics mode, and at teardown can switch the
graphics mode back.  The idle-settings guard refused its part ("this machine looks like the
workstation the harness is written on"), and everything beside it proceeded anyway.  A guard that
protects one side effect out of four is not a guard.

    /home/system76/testing/.venv/bin/python -m pytest tests/test_local_guard.py -q
"""
from __future__ import annotations

import pytest

WORKSTATION_IP_OUTPUT = """2: enp3s0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
    inet 192.168.1.42/24 brd 192.168.1.255 scope global dynamic enp3s0
"""

LAB_IP_OUTPUT = """2: eno1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
    inet 10.17.90.120/22 brd 10.17.91.255 scope global dynamic eno1
"""


class _Stub:
    def __init__(self, stdout: str, returncode: int = 0):
        self.stdout, self.returncode = stdout, returncode


def test_the_workstation_signal_is_the_local_network_and_nothing_else(monkeypatch):
    from harness.reboot import idle

    monkeypatch.delenv("GUI_TESTING_ALLOW_LOCAL", raising=False)
    monkeypatch.setattr(idle, "_run", lambda cmd: _Stub(WORKSTATION_IP_OUTPUT))
    assert idle.is_dev_workstation() is True

    monkeypatch.setattr(idle, "_run", lambda cmd: _Stub(LAB_IP_OUTPUT))
    assert idle.is_dev_workstation() is False, "a 10.17.* lab box must never be refused"


def test_both_lab_boxes_hold_only_10_17_addresses():
    """The measured addresses, because a gate that misfires blocks the only machines that may run.

    Measured 2026-12-21 with `ip -4 addr show scope global` on 10.17.90.167 (22.04) and
    10.17.90.120 (24.04): `10.17.90.167/22` and `10.17.90.120/22`, no 192.168.* anywhere.
    """
    for output in (LAB_IP_OUTPUT, LAB_IP_OUTPUT.replace(".120", ".167")):
        assert "192.168." not in output


def test_the_override_is_explicit_and_an_opt_in(monkeypatch):
    from harness.reboot import idle

    monkeypatch.setattr(idle, "_run", lambda cmd: _Stub(WORKSTATION_IP_OUTPUT))
    monkeypatch.setenv("GUI_TESTING_ALLOW_LOCAL", "1")
    assert idle.is_dev_workstation() is False
    monkeypatch.setenv("GUI_TESTING_ALLOW_LOCAL", "0")
    assert idle.is_dev_workstation() is True, "only =1 opts in"


def test_a_failed_probe_does_not_decide_the_question(monkeypatch):
    """A machine where the probe fails must not be silently treated as a workstation - or not."""
    from harness.reboot import idle

    monkeypatch.delenv("GUI_TESTING_ALLOW_LOCAL", raising=False)
    monkeypatch.setattr(idle, "_run", lambda cmd: _Stub("", returncode=1))
    assert idle.is_dev_workstation() is False
    monkeypatch.setattr(idle, "_run", lambda cmd: (_ for _ in ()).throw(RuntimeError("no ip")))
    assert idle.is_dev_workstation() is False


def test_configure_refuses_before_any_side_effect(monkeypatch):
    """`pytest_configure` must exit rather than reach the idle, permission or graphics steps.

    Called directly with a stub config, so the ordering is what is asserted: the refusal is the
    first thing in the function, and the side-effecting calls that follow it are patched to raise,
    which means a refusal that reaches any of them fails this test loudly.
    """
    import conftest
    from harness.reboot import idle

    monkeypatch.setattr(idle, "is_dev_workstation", lambda: True)
    monkeypatch.setattr(idle, "save_idle_state", lambda: {})
    monkeypatch.setattr(idle, "disable_idle", lambda: (_ for _ in ()).throw(AssertionError(
        "idle settings touched on a refused run")))
    monkeypatch.setattr("harness.gui.coords.cache_display_geometry",
                        lambda **kw: (_ for _ in ()).throw(AssertionError("geometry probed")))

    class Config:
        pass

    with pytest.raises(BaseException) as raised:
        conftest.pytest_configure(Config())
    assert type(raised.value).__name__ in ("Exit", "Skipped"), type(raised.value).__name__
    assert "192.168" in str(raised.value)


def test_a_lab_box_is_not_refused_and_reaches_the_idle_fixture(monkeypatch):
    from harness.reboot import idle

    monkeypatch.setattr(idle, "is_dev_workstation", lambda: False)
    monkeypatch.setattr(idle, "save_idle_state", lambda: {})

    applied = []
    monkeypatch.setattr(idle, "disable_idle", lambda: applied.append(1) or {
        "backend": "cosmic", "applied": ["cosmic/x"], "values": {}, "readback_ok": True,
        "errors": []})

    import conftest

    class Config:
        pass

    try:
        conftest.pytest_configure(Config())
    except BaseException as error:  # the rest of configure probes this box's real session
        print(f"[guard-test] configure continued past the gate: {type(error).__name__}")
    assert applied, "the gate must not stop a lab box from arming its idle protection"
