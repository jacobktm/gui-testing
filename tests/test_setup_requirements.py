"""The requirement report, proven to report gaps - on a faked apt, not on a real box.

Runs offline: `which`, `dpkg_installed` and the apt query are stubbed, so the *reasoning* is what is
tested (which candidate to name, which suites become unrunnable, what counts as a complete endpoint)
and no package is installed or removed anywhere.

The data itself is measured on the lab boxes, 2026-12-21, with `dpkg -S $(command -v <cmd>)`:
`wpctl` <- wireplumber, `pactl` <- pulseaudio-utils, `pw-play` <- **pipewire-bin**, `cosmic-randr` <-
cosmic-randr, `xdg-settings` <- xdg-utils.  `scripts/check_setup.py --suite cosmic-settings` exits 0
on 10.17.90.120, which is the positive half; this file is the negative half.

    /home/system76/testing/.venv/bin/python -m pytest tests/test_setup_requirements.py -q
"""
from __future__ import annotations

import json

import pytest

from harness import setup_requirements as sr

PRESENT = {
    "dotool": "/usr/local/bin/dotool",
    "dotoold": "/usr/local/bin/dotoold",
    "tesseract": "/usr/bin/tesseract",
    "cosmic-randr": "/usr/bin/cosmic-randr",
    "cosmic-settings": "/usr/bin/cosmic-settings",
    "cosmic-screenshot": "/usr/bin/cosmic-screenshot",
    "cosmic-term": "/usr/bin/cosmic-term",
    "wpctl": "/usr/bin/wpctl",
    "pactl": "/usr/bin/pactl",
    "pw-play": "/usr/bin/pw-play",
    "nmcli": "/usr/bin/nmcli",
    "bluetoothctl": "/usr/bin/bluetoothctl",
    "rfkill": "/usr/sbin/rfkill",
    "timedatectl": "/usr/bin/timedatectl",
    "hostnamectl": "/usr/bin/hostnamectl",
    "xdg-settings": "/usr/bin/xdg-settings",
    "system76-power": "/usr/sbin/system76-power",
    "libinput": "/usr/bin/libinput",
}

# `apt-cache policy pipewire-bin pipewire-tools` on 24.04: pipewire-bin has a candidate,
# pipewire-tools is not a known package name on that release.
APT_POLICY_2404 = """pipewire-bin:
  Installed: 1.0.5-1
  Candidate: 1.0.5-1
  Version table:
 *** 1.0.5-1 500
        500 http://us.archive.ubuntu.com/ubuntu noble/main amd64 Packages

N: Unable to find package pipewire-tools
"""


class _Completed:
    def __init__(self, stdout="", returncode=0):
        self.stdout, self.returncode = stdout, returncode


def _shutil_without(monkeypatch, which):
    """Replace the module reference inside `setup_requirements`, not the global `shutil`."""
    import types

    if callable(which):
        monkeypatch.setattr(sr, "shutil", types.SimpleNamespace(which=which))
    else:
        monkeypatch.setattr(sr, "shutil", types.SimpleNamespace(which=lambda name: which.get(name)))


def _subprocess_returning(monkeypatch, stdout="", returncode=0):
    import types

    monkeypatch.setattr(sr, "subprocess", types.SimpleNamespace(
        run=lambda *a, **k: _Completed(stdout, returncode)))


@pytest.fixture
def complete_box(monkeypatch, tmp_path):
    """A box that has everything, so any gap the report finds is one the test created."""
    _shutil_without(monkeypatch, PRESENT)
    _subprocess_returning(monkeypatch, APT_POLICY_2404)
    monkeypatch.setattr(sr, "dpkg_installed", lambda package: True)
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"llm": {"provider": "strata",
                                          "strata": {"host": "10.17.89.90", "port": 8002,
                                                     "model": "qwen3.6-35b-a3b-ud-q4_k_xl"}}}),
                      encoding="utf-8")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "COSMIC")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.delenv("DISPLAY", raising=False)
    return tmp_path


def test_a_fully_provisioned_box_passes(complete_box):
    report = sr.verify(suites=("system76-power", "cosmic-settings"), root=complete_box)
    assert report["ok"] is True, report["missing"]
    assert report["missing"] == []
    assert report["endpoint"]["complete"] is True
    assert report["endpoint"]["model"] == "qwen3.6-35b-a3b-ud-q4_k_xl"
    assert report["session"]["wayland"] == "wayland-1" and report["session"]["missing"] == []


def test_a_missing_ocr_pack_names_the_package_that_fixes_it(complete_box, monkeypatch):
    """The failure this data exists for: empty OCR text reading as a blank page.

    Asserted on the *candidate*, because the package name is what a person types.
    """
    def which(name):
        return None if name == "tesseract" else PRESENT.get(name)

    _shutil_without(monkeypatch, which)
    monkeypatch.setattr(sr, "dpkg_installed",
                        lambda package: package not in ("tesseract-ocr", "tesseract-ocr-eng",
                                                        "tesseract-ocr-osd"))
    report = sr.verify(suites=("cosmic-settings",), root=complete_box)
    assert report["ok"] is False
    entry = [item for item in report["missing"] if item["name"] == "tesseract"][0]
    assert entry["kind"] == "tool", "pytest.sh refuses on kind=tool and warns on kind=session"
    assert "tesseract" in entry["problems"][0]
    assert entry["install"], "no package named means no actionable report"
    assert any(name in entry["install"] for name in ("tesseract-ocr", "tesseract-ocr-eng"))
    assert "OCR" in entry["why"] or "text" in entry["why"]
    assert [item["name"] for item in report["cannot_run"]] == ["tesseract"]


def test_the_pw_play_candidate_follows_the_release(complete_box, monkeypatch):
    """24.04 has pipewire-bin, not pipewire-tools; the candidate must be the one apt knows."""
    monkeypatch.setattr(sr.subprocess, "run", lambda *a, **k: _Completed(stdout=APT_POLICY_2404))
    assert sr.apt_candidate(("pipewire-bin", "pipewire-tools")) == "pipewire-bin"
    newer = APT_POLICY_2404.replace("pipewire-bin:", "something-else:")
    monkeypatch.setattr(sr.subprocess, "run", lambda *a, **k: _Completed(stdout=newer))
    assert sr.apt_candidate(("pipewire-bin", "pipewire-tools")) is None, \
        "no candidate is reported as none, not as a guessed name"


def test_a_vision_endpoint_that_parses_but_is_empty_is_a_failure(complete_box):
    (complete_box / "config.json").write_text(json.dumps({"llm": {"provider": "strata",
                                                                  "strata": {"host": ""}}}),
                                              encoding="utf-8")
    report = sr.verify(suites=("cosmic-settings",), root=complete_box)
    assert report["ok"] is False
    assert [item["name"] for item in report["missing"]] == ["vision endpoint"]
    assert report["missing"][0]["kind"] == "config", "an incomplete config is fatal, not a warning"
    assert "incomplete" in report["missing"][0]["problems"][0]
    assert report["endpoint"]["complete"] is False and report["endpoint"]["host"] == ""


def test_a_broken_config_file_is_reported_rather_than_raising(complete_box):
    (complete_box / "config.json").write_text("{not json", encoding="utf-8")
    endpoint = sr.config_endpoint(complete_box)
    assert endpoint["present"] is True and endpoint["parses"] is False
    assert "Expecting" in endpoint["reason"] or "json" in endpoint["reason"].lower()


def test_no_config_file_points_at_setup(complete_box):
    (complete_box / "config.json").unlink()
    assert sr.config_endpoint(complete_box) == {"present": False, "reason": "no config.json; run ./setup.sh"}


def test_an_ssh_session_without_desktop_variables_refuses_a_run(complete_box, monkeypatch):
    """The 2026-12-11 geometry failure: a 3840x2400 panel resolved as 1920x1080 over ssh."""
    for name in ("WAYLAND_DISPLAY", "DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
                 "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE"):
        monkeypatch.delenv(name, raising=False)
    report = sr.verify(suites=("cosmic-settings",), root=complete_box)
    assert report["ok"] is False
    assert [item["name"] for item in report["missing"]] == ["session environment"]
    assert report["missing"][0]["kind"] == "session", \
        "conftest finds the Wayland socket itself, so this is a warning and must not stop a run"
    session = report["session"]
    assert session["has_session"] is False
    assert "DBUS_SESSION_BUS_ADDRESS" in session["missing"]


def test_a_suite_witness_gap_is_listed_as_a_suite_gap(complete_box, monkeypatch):
    """Bluetooth is optional and says so; a Sound witness is required and blocks the suite."""
    def which(name):
        if name in ("bluetoothctl", "wpctl"):
            return None
        return PRESENT.get(name)

    monkeypatch.setattr(sr.shutil, "which", which)
    report = sr.verify(suites=("cosmic-settings",), root=complete_box)
    optional = [item["name"] for item in report["missing_optional"]]
    required = [item["name"] for item in report["missing"]]
    assert optional == ["bluetooth witnesses"], "no package supplies a paired device in range"
    assert required == ["audio witnesses"]
    assert report["ok"] is False


def test_the_install_path_resolves_candidates_before_asking_for_sudo(complete_box):
    wanted = ["tesseract-ocr-eng", "wireplumber", "wireplumber"]
    assert sr.apply_apt(wanted) == [
        "sudo apt-get install -y tesseract-ocr-eng wireplumber"], "dry run, deduplicated, sorted"
    assert sr.apply_apt([]) == []
