"""Find the Wayland compositor this machine is actually running.

Everything that asks the display server a question - `cosmic-randr` for the
panel geometry, `cosmic-screenshot` for a frame, GDK for the monitor under a
window - resolves the compositor from ``$WAYLAND_DISPLAY``.  A run started from
ssh has no session environment, so that variable is simply unset even though a
compositor is running, and the tools fail.  The conventional name is also not
guaranteed: on the Pop!_OS 24.04/COSMIC test machine of 2026-12-11 the socket in
``/run/user/1000`` is ``wayland-1``, so a caller that hardcoded ``wayland-0``
failed too (``WaylandConnection(NoCompositor)``).

The consequence is not a clean error.  `get_display_resolution()` had a final
``return (1920, 1080)``, so a harness that could not reach the compositor went
on computing click coordinates for a panel it had never measured - on that
machine, 1920x1080 against a real 3840x2400 (16:10) eDP panel - and reported the
misses as GUI test failures on a healthy desktop.  Locating the socket is what
makes an ssh-driven run on a Wayland machine meaningful at all.
"""

from __future__ import annotations

import os
import re
import stat

_WAYLAND_NAME = re.compile(r"^wayland-[0-9]+$")

_resolved: str | None = None
_resolved_note = ""


def runtime_dir() -> str:
    """The user's runtime directory, where the compositor sockets live."""
    rd = os.environ.get("XDG_RUNTIME_DIR")
    if rd and os.path.isdir(rd):
        return rd
    inferred = f"/run/user/{os.getuid()}"
    return inferred if os.path.isdir(inferred) else ""


def candidate_sockets() -> list[str]:
    """Display names in the runtime directory whose socket file exists.

    ``wayland-1.lock`` is a lock file, not a display, and naming it produces the
    same NoCompositor error as naming nothing, so only exact
    ``wayland-<n>`` socket entries are offered.
    """
    rd = runtime_dir()
    if not rd:
        return []
    found: list[str] = []
    try:
        for name in sorted(os.listdir(rd)):
            if not _WAYLAND_NAME.match(name):
                continue
            try:
                if stat.S_ISSOCK(os.stat(os.path.join(rd, name)).st_mode):
                    found.append(name)
            except OSError:
                continue
    except OSError:
        return []
    # A compositor normally takes wayland-0; if it did not, the lowest free name
    # is still the most likely primary session.
    found.sort(key=lambda n: int(n.split("-")[1]))
    return found


def ensure_wayland_display(*, force: bool = False) -> tuple[str | None, str]:
    """Point ``WAYLAND_DISPLAY`` at a compositor that is really running.

    Returns ``(display, note)``.  ``display`` is None when there is no Wayland
    socket to find - a headless ssh session, or an X11-only machine - which is
    information the caller should record rather than paper over.  The chosen name
    is written into ``os.environ`` so subprocesses launched later inherit it.
    """
    global _resolved, _resolved_note
    if _resolved is not None and not force:
        return _resolved, _resolved_note

    current = os.environ.get("WAYLAND_DISPLAY", "").strip()
    rd = runtime_dir()

    def ensure_session_bus(runtime: str | None) -> None:
        """Give subprocesses the session bus, which COSMIC's screenshot needs.

        Measured on Pop!_OS 26.04: `cosmic-screenshot --interactive=false --notify=false`
        reaches the compositor through the screenshot portal, i.e. over the D-Bus session
        bus, not only over Wayland.  Driven from ssh there is no DBUS_SESSION_BUS_ADDRESS in
        the environment, and the command does not fail or explain itself - it waits until the
        capture timeout, which reads as "the desktop is unresponsive".  The socket sits at
        $XDG_RUNTIME_DIR/bus, so it can be derived rather than guessed.
        """
        if not runtime or os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
            return
        bus = os.path.join(runtime, "bus")
        if os.path.exists(bus):
            os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"

    if current and rd and os.path.exists(os.path.join(rd, current)):
        ensure_session_bus(rd)
        _resolved, _resolved_note = current, "inherited from the environment"
        return _resolved, _resolved_note

    candidates = candidate_sockets()
    if not candidates:
        _resolved, _resolved_note = None, f"no wayland-N socket in {rd or 'a usable XDG_RUNTIME_DIR'}"
        return _resolved, _resolved_note

    chosen = candidates[0]
    os.environ["WAYLAND_DISPLAY"] = chosen
    if rd and not os.environ.get("XDG_RUNTIME_DIR"):
        os.environ["XDG_RUNTIME_DIR"] = rd
    ensure_session_bus(rd)
    _resolved_note = (
        f"was {current!r}, found {chosen} in {rd}"
        + (f" (candidates: {', '.join(candidates)})" if len(candidates) > 1 else "")
    )
    _resolved = chosen
    return _resolved, _resolved_note


def wayland_display(*, force: bool = False) -> str | None:
    """The display name to use, or None.  Sets the environment as a side effect."""
    return ensure_wayland_display(force=force)[0]


def scale_factor() -> float | None:
    """What the compositor says the output scale is, as a plain number.

    COSMIC on the 24.04 test machine runs a 3840x2400 panel at **200%**, so its
    logical size is 1920x1200: the panel, its tray and the menus hanging off it
    are laid out in logical pixels and then scaled, while a screenshot is full
    physical resolution.  A coordinate measured against one has to be compared
    against the other, or every click is placed by the wrong arithmetic.
    """
    import re
    import subprocess

    try:
        ensure_wayland_display()
        out = subprocess.run(
            ["cosmic-randr", "list"], capture_output=True, text=True, timeout=8
        ).stdout
        clean = re.sub(r"\x1b\[[0-9;]*m", "", out)
        match = re.search(r"Scale:\s*(\d+(?:\.\d+)?)\s*%", clean)
        if match:
            value = float(match.group(1)) / 100.0
            if value > 0:
                return value
    except Exception:
        pass
    try:
        from .display import get_monitors

        monitors = get_monitors()
        if monitors and monitors[0].get("scale"):
            return float(monitors[0]["scale"])
    except Exception:
        pass
    return None


def cosmic_output_mode() -> tuple[int, int] | None:
    """The current output mode as the firmware reports it (physical pixels).

    ``cosmic-randr list`` on the 24.04 test machine prints
    ``3840x2400 @ 120.000 Hz (current)`` with ``Scale: 200%`` next to it, so the
    mode is the physical size and the shell lays the panel out at a quarter of
    that.  Used here to tell whether another resolver already did the scaling.
    """
    import re
    import subprocess

    try:
        ensure_wayland_display()
        out = subprocess.run(
            ["cosmic-randr", "list"], capture_output=True, text=True, timeout=8
        ).stdout
        clean = re.sub(r"\x1b\[[0-9;]*m", "", out)
        for line in clean.splitlines():
            stripped = line.strip()
            if "current" in stripped and "x" in stripped.split()[0]:
                width, _, height = stripped.split()[0].partition("x")
                return (int(width), int(height))
    except Exception:
        return None
    return None


def logical_resolution() -> tuple[int, int] | None:
    """Panel size in the compositor's logical units, or None if unknown.

    Divides by the scale factor **only when the geometry it was given is the
    physical mode**.  That condition matters: ``get_display_resolution()`` asks
    GDK first, and GDK already reports the scaled size - 1920x1200 for the
    3840x2400 panel at 200% - so dividing that again returned 960x600 and the
    bundle reported a panel size that exists nowhere on the machine.  Harmless
    while both numbers are 16:10, because a same-aspect transform is the
    identity, and wrong the moment the two disagree.

    On a box with more than one output, answering from `cosmic-randr` text with
    two independent regex scans is worse than wrong, and measured on the 24.04
    box on 2026-12-25 after a second monitor was attached: `scale_factor()` took
    the first ``Scale:`` in the dump (200% - the eDP) and `cosmic_output_mode()`
    took the first current-mode line (1920x1080 - the HDMI, which happened to be
    listed first that run), so the geometry matched a mode, got divided by the
    *other* output's scale, and ``coord_source`` reported **960x540** - a panel
    size belonging to no output at all, feeding the aspect transform of every
    stored coordinate in the run.  The per-output parse knows each output's own
    scale and mode, and the resolved geometry belongs to exactly one of them, so
    that is what answers now; the old scan-based path remains only for sessions
    `cosmic-randr` cannot describe.
    """
    try:
        from ..gui.coords import get_display_resolution

        width, height = get_display_resolution()
    except Exception:
        return None

    try:
        from .randr import cosmic_randr, enabled_outputs

        live = enabled_outputs(cosmic_randr())
    except Exception:
        live = []
    for output in live:
        if output.logical == (width, height):
            # The resolver already reported logical units for this output.
            return (width, height)
        if output.mode and (output.mode[0], output.mode[1]) == (width, height):
            # The resolver reported this output's physical mode: scale *this*
            # output's own factor, which is the one the Output carries.
            return output.logical
    if live:
        # cosmic-randr lists outputs but none matches the resolved geometry - a
        # mode change between the two calls, or a resolver that looked somewhere
        # else.  Trust the resolver: mixing two outputs' numbers is the failure
        # measured above, and guessing is not better than reporting what one
        # resolver actually saw.
        return (width, height)

    scale = scale_factor()
    if not scale or scale == 1.0:
        return (width, height)
    mode = cosmic_output_mode()
    if mode and mode == (width, height):
        # The geometry came from the mode line: physical pixels, needs scaling.
        return (int(round(width / scale)), int(round(height / scale)))
    # GDK/xrandr report the size the compositor places pointers in, already
    # scaled.  cosmic_output_mode() being None also lands here: with no mode to
    # compare against, trusting the resolver beats guessing that it is physical.
    return (width, height)

