"""Everything a run needs on the machine, declared in one place and checkable.

Why this module exists: the harness has acquired dependencies in three different ways - apt
packages in `setup.sh`, an ad-hoc `pip install` line, and tools that were simply present on the
boxes because someone installed them by hand.  A missing piece then shows up far from its cause:
no `tesseract-ocr-eng` means every text-targeted check reads an empty page and looks like the
product refusing to draw; no `wpctl` means a sound item's witness is empty and looks like the
product refusing to change volume.  Both were discovered mid-run, hours after setup.

So the requirements live here, as data, with the package that provides each command measured on
real boxes:

* Pop!_OS 24.04 (COSMIC), 2026-12-21 - `dpkg -S $(command -v <cmd>)` for every command below, e.g.
  `wpctl` <- wireplumber, `pactl` <- pulseaudio-utils, `pw-play` <- **pipewire-bin**,
  `cosmic-randr` <- cosmic-randr, `xdg-settings` <- xdg-utils.
* Package names differ between releases, which is why a command can list several candidate
  packages: `pipewire-bin` on 24.04, `pipewire-tools` on newer.  The first candidate apt knows
  about is the one installed.

`scripts/check_setup.py` is the front door: it reports what is present, what is missing, and -
the part a setup log usually omits - which checks this box therefore cannot run.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Requirement:
    """One thing a run needs, and the failure it prevents.

    `why` is not decoration: it names the symptom a missing piece produces, so a report can be
    read by someone who has not seen the failure mode before.
    """

    name: str
    packages: tuple[str, ...] = ()
    imports: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()
    suites: tuple[str, ...] = ()
    required: bool = True
    why: str = ""

    @property
    def label(self) -> str:
        return self.name


# ==============================================================================
# Base requirements: every run, on every release, needs these
# ==============================================================================
BASE_REQUIREMENTS: tuple[Requirement, ...] = (
    Requirement(
        name="dotool",
        commands=("dotool", "dotoold"),
        required=True,
        why="all input is injected through dotool (uinput), on X11 and Wayland alike; without it "
            "every GUI check clicks nothing",
    ),
    Requirement(
        name="uinput access",
        required=True,
        why="dotool needs to write /dev/uinput, granted to the `input` group by its udev rule; "
            "group membership needs a fresh login, so a failure here looks like a dead desktop",
    ),
    Requirement(
        name="tesseract",
        packages=("tesseract-ocr", "tesseract-ocr-eng", "tesseract-ocr-osd"),
        commands=("tesseract",),
        required=True,
        why="text targeting and page reading are OCR over a screenshot; a missing language pack "
            "returns empty text, which reads as a page with no words on it rather than as a "
            "missing package.  eng is pulled in by tesseract-ocr today, and pinning it here is "
            "what keeps that true on a box installed from a minimal image",
    ),
    Requirement(
        name="opencv",
        packages=(),
        imports=("cv2", "numpy"),
        required=True,
        why="set-of-mark segmentation, frame differencing and shape witnesses; setup.sh pip "
            "installs it and pyproject now declares it, so `pip install -e .[dev]` is enough",
    ),
    Requirement(
        name="vision endpoint configured",
        required=True,
        why="config.json must name an LLM host, port and model; an empty host parses fine and "
            "only announces itself as vision failures partway through a run",
    ),
    Requirement(
        name="session environment",
        required=True,
        why="a run started over ssh has no WAYLAND_DISPLAY, DISPLAY or DBUS_SESSION_BUS_ADDRESS, "
            "and then geometry resolves to the wrong panel - measured 2026-12-11 on the 24.04 "
            "box, where a 3840x2400 panel resolved as 1920x1080",
    ),
    Requirement(
        name="libinput-tools",
        packages=("libinput-tools",),
        commands=("libinput",),
        required=False,
        why="diagnosing pointer/touchpad input; no checklist item depends on it",
    ),
    Requirement(
        name="python3-gi",
        packages=("python3-gi",),
        imports=("gi",),
        required=False,
        why="GDK geometry on GNOME sessions; COSMIC resolves geometry from cosmic-randr instead",
    ),
)


# ==============================================================================
# Per-suite requirements
#
# A suite's witnesses are part of the suite: an item that asserts on `wpctl get-volume` needs
# wireplumber on the box, and saying so here is what turns "witness empty" into "box incomplete".
# ==============================================================================
SYSTEM76_POWER_REQUIREMENTS: tuple[Requirement, ...] = (
    Requirement(
        name="system76-power",
        packages=("system76-power",),
        commands=("system76-power",),
        suites=("system76-power",),
        required=True,
        why="the program under test; also the witness for the COSMIC power-mode item",
    ),
)

COSMIC_SETTINGS_REQUIREMENTS: tuple[Requirement, ...] = (
    Requirement(
        name="cosmic-settings",
        packages=("cosmic-settings",),
        commands=("cosmic-settings",),
        suites=("cosmic-settings",),
        required=True,
        why="the program under test",
    ),
    Requirement(
        name="cosmic-randr",
        packages=("cosmic-randr",),
        commands=("cosmic-randr",),
        suites=("cosmic-settings",),
        required=True,
        why="both the witness for every Displays item and the source of the layout the clicks are "
            "converted through; without it the harness cannot know the output geometry it is "
            "aiming at",
    ),
    Requirement(
        name="cosmic-screenshot",
        packages=("cosmic-screenshot",),
        commands=("cosmic-screenshot",),
        suites=("cosmic-settings",),
        required=True,
        why="the portal capture used on COSMIC; the fallback chain ends at a Shift+Print shortcut, "
            "which is slower and gives no frame when the panel is unreachable",
    ),
    Requirement(
        name="cosmic-term",
        packages=("cosmic-term",),
        commands=("cosmic-term",),
        suites=("cosmic-settings",),
        required=False,
        why="the terminal window a Super-T / default-terminal check waits to see appear",
    ),
    Requirement(
        name="audio witnesses",
        packages=("wireplumber", "pulseaudio-utils", "pipewire-bin", "pipewire-tools"),
        commands=("wpctl", "pactl", "pw-play"),
        suites=("cosmic-settings",),
        required=True,
        why="the Sound items assert on `wpctl get-volume`, `pactl list sinks|cards` and a played "
            "stream; pw-play is what puts a stream on the Applications sub-page so its presence "
            "and removal can be checked at all.  Package name differs by release",
    ),
    Requirement(
        name="network witnesses",
        packages=("network-manager",),
        commands=("nmcli",),
        suites=("cosmic-settings",),
        required=True,
        why="the Wi-Fi item's witness, and the record of what to restore afterwards",
    ),
    Requirement(
        name="bluetooth witnesses",
        packages=("bluez",),
        commands=("bluetoothctl",),
        suites=("cosmic-settings",),
        required=False,
        why="the three Bluetooth items; they also need a paired device in range, which no package "
            "supplies",
    ),
    Requirement(
        name="system witnesses",
        packages=("systemd", "rfkill", "xdg-utils"),
        commands=("timedatectl", "hostnamectl", "rfkill", "xdg-settings"),
        suites=("cosmic-settings",),
        required=True,
        why="time zone, hostname, rfkill and default-app assertions - each of those items has an "
            "out-of-band witness, and a missing binary silently turns it into an empty string",
    ),
    Requirement(
        name="power profile witnesses",
        packages=("system76-power",),
        commands=("system76-power",),
        suites=("cosmic-settings",),
        required=True,
        why="the power-mode item's witness is `system76-power profile` and "
            "net.hadess.PowerProfiles ActiveProfile; measured on the 24.04 box that no config key "
            "is written, so the daemon is the only witness",
    ),
    Requirement(
        name="second output",
        required=False,
        suites=("cosmic-settings",),
        why="the Displays items need a second enabled output.  A box with one panel cannot run "
            "them, and that has to be reported as a hardware gap rather than a passing suite",
    ),
)


SUITES = {
    "system76-power": SYSTEM76_POWER_REQUIREMENTS,
    "cosmic-settings": COSMIC_SETTINGS_REQUIREMENTS,
}


def which(command: str) -> str | None:
    return shutil.which(command)


def dpkg_installed(package: str) -> bool:
    done = subprocess.run(["dpkg-query", "-W", "-f=${Status}", package],
                          capture_output=True, text=True)
    return "install ok installed" in done.stdout


def apt_candidate(packages: tuple[str, ...]) -> str | None:
    """The first candidate package apt knows about on this release."""
    if not packages:
        return None
    done = subprocess.run(["apt-cache", "policy", *packages], capture_output=True, text=True)
    known = set()
    for block in done.stdout.split("\n\n"):
        head = block.strip().split(":")
        if head and head[0].strip():
            known.add(head[0].strip())
    for package in packages:
        if package in known:
            return package
    return None


def config_endpoint(root: Path) -> dict:
    """What config.json says about the vision endpoint."""
    path = root / "config.json"
    if not path.is_file():
        return {"present": False, "reason": "no config.json; run ./setup.sh"}
    import json

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return {"present": True, "parses": False, "reason": str(error)}
    llm = data.get("llm") or {}
    provider = llm.get("provider") or "ollama"
    settings = llm.get(provider) or {}
    host = settings.get("host") or settings.get("REMOTE_OLLAMA_IP") or ""
    port = settings.get("port") or settings.get("REMOTE_OLLAMA_PORT") or ""
    model = settings.get("model") or ""
    return {"present": True, "parses": True, "provider": provider, "host": host,
            "port": str(port), "model": model,
            "complete": bool(host and port and model)}


def session_environment() -> dict:
    """The variables that locate a desktop session, and what is missing."""
    wayland = os.environ.get("WAYLAND_DISPLAY", "")
    x11 = os.environ.get("DISPLAY", "")
    wanted = {
        "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR", ""),
        "DBUS_SESSION_BUS_ADDRESS": os.environ.get("DBUS_SESSION_BUS_ADDRESS", ""),
        "XDG_CURRENT_DESKTOP": os.environ.get("XDG_CURRENT_DESKTOP", ""),
        "XDG_SESSION_TYPE": os.environ.get("XDG_SESSION_TYPE", ""),
    }
    missing = [name for name, value in wanted.items() if not value]
    return {"wayland": wayland, "x11": x11, "has_session": bool(wayland or x11),
            "missing": missing}


def verify(suites: tuple[str, ...] = (), root: Path | None = None) -> dict:
    """Check every requirement for the base set plus the named suites."""
    root = Path(root or Path(__file__).resolve().parents[1])
    requirements = list(BASE_REQUIREMENTS)
    for suite in suites:
        requirements.extend(SUITES.get(suite, ()))
    endpoint = config_endpoint(root)
    session = session_environment()

    report = {"suites": list(suites), "ok": True, "missing": [], "missing_optional": [],
              "cannot_run": [], "endpoint": endpoint, "session": session, "checked": []}
    for requirement in requirements:
        problems, notes = [], []
        for command in requirement.commands:
            found = which(command)
            if not found:
                candidates = apt_candidate(requirement.packages)
                problems.append("command %r not found%s"
                                % (command, " (would install %s)" % candidates
                                   if candidates else ", no candidate package known"))
        for module in requirement.imports:
            probe = subprocess.run([sys.executable, "-c", "import %s" % module],
                                   capture_output=True, text=True)
            if probe.returncode != 0:
                problems.append("python module %r not importable in %s" % (module, sys.executable))
        installed = [package for package in requirement.packages if dpkg_installed(package)]
        if problems:
            entry = {"name": requirement.name, "kind": "tool", "problems": problems,
                     "packages_installed": installed, "why": requirement.why,
                     "install": [package for package in requirement.packages
                                 if not dpkg_installed(package)]}
            if requirement.required:
                report["missing"].append(entry)
                report["ok"] = False
            else:
                report["missing_optional"].append(entry)
            report["cannot_run"].append({"name": requirement.name, "required": requirement.required})
        report["checked"].append({"name": requirement.name, "required": requirement.required,
                                  "packages_installed": installed,
                                  "commands": {command: which(command)
                                               for command in requirement.commands}})

    if not endpoint.get("complete"):
        report["missing"].append({"name": "vision endpoint", "kind": "config",
                                  "problems": [endpoint.get("reason")
                                               or "host/port/model incomplete"],
                                  "why": "every detection step needs the vision server",
                                  "install": []})
        report["ok"] = False
        report["cannot_run"].append({"name": "vision endpoint", "required": True})
    if not session["has_session"]:
        report["missing"].append({"name": "session environment", "kind": "session",
                                  "problems": ["no WAYLAND_DISPLAY or DISPLAY in the environment"],
                                  "why": "geometry, capture and input all resolve the session from "
                                         "the environment", "install": []})
        report["ok"] = False
        report["cannot_run"].append({"name": "session environment", "required": True})
    return report


def apply_apt(packages: list[str], *, dry_run: bool = True) -> list[str]:
    """Install the named packages.  Returns the commands that were (or would be) run."""
    if not packages:
        return []
    command = ["sudo", "apt-get", "install", "-y", *sorted(set(packages))]
    if dry_run:
        return [" ".join(command)]
    subprocess.run(command, check=False)
    return [" ".join(command)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", action="append", default=[], choices=sorted(SUITES),
                        help="include a suite's requirements; repeatable")
    parser.add_argument("--install", action="store_true",
                        help="install missing apt packages (candidate resolved per release)")
    parser.add_argument("--json", action="store_true", help="machine-readable report")
    args = parser.parse_args(argv)

    report = verify(suites=tuple(args.suite))
    if args.install:
        wanted = [package for entry in report["missing"] + report["missing_optional"]
                  for package in entry["install"]]
        for line in apply_apt(wanted, dry_run=False):
            print("ran:", line)
        report = verify(suites=tuple(args.suite))

    if args.json:
        import json

        print(json.dumps(report, indent=2))
    else:
        print("suites checked:", ", ".join(args.suite) or "(base only)")
        print("vision endpoint: %s" % ("complete (%s://%s:%s model %s)"
                                       % (report["endpoint"].get("provider"),
                                          report["endpoint"].get("host"),
                                          report["endpoint"].get("port"),
                                          report["endpoint"].get("model"))
                                       if report["endpoint"].get("complete")
                                       else "INCOMPLETE - %s" % report["endpoint"].get("reason")))
        print("session: wayland=%r x11=%r missing=%s"
              % (report["session"]["wayland"], report["session"]["x11"],
                 report["session"]["missing"] or "none"))
        for entry in report["missing"]:
            print("MISSING  %-24s %s" % (entry["name"], "; ".join(entry["problems"])))
            print("         -> %s" % entry["why"])
        for entry in report["missing_optional"]:
            print("optional %-24s %s" % (entry["name"], "; ".join(entry["problems"])))
        if not report["missing"]:
            print("all required requirements met")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
