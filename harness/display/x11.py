"""Find the X server this machine is already running.

The Wayland problem has an X11 twin.  A run started from ssh has no session
environment, so `DISPLAY` and `XAUTHORITY` are unset; `xrandr` then answers
nothing useful, GDK cannot open the display, and a harness that resolves the panel
size by asking the display server knows nothing about the panel.  Hardcoding
`:0` is not enough either - a second X server (`:1`) is common on multi-seat and
development machines, and on GNOME the authority file is not `~/.Xauthority` but
one owned by the display manager.

This sets the two variables a display-server query needs, from what the machine
actually has, and says how it decided.
"""

from __future__ import annotations

import glob
import os
import re
import stat

_resolved: str | None = None
_resolved_note = ""

# Where a display manager keeps the session authority file, in the order they are
# seen in practice on the machines this harness drives.
def _authority_candidates() -> list[str]:
    uid = os.getuid()
    home = os.path.expanduser("~")
    return [
        f"/run/user/{uid}/gdm/Xauthority",
        os.path.join(home, ".Xauthority"),
        f"/run/user/{uid}/.Xauthority",
        *sorted(glob.glob(f"/run/user/{uid}/mutter-Xwaylandauth.*")),
        *sorted(glob.glob(os.path.join(home, ".mutter-Xwaylandauth.*"))),
    ]


def server_sockets() -> list[str]:
    """Display numbers with an X server socket in `/tmp/.X11-unix`."""
    found: list[str] = []
    for path in sorted(glob.glob("/tmp/.X11-unix/X*")):
        name = os.path.basename(path)
        if not re.fullmatch(r"X[0-9]+", name):
            continue
        try:
            if stat.S_ISSOCK(os.stat(path).st_mode):
                found.append(f":{name[1:]}")
        except OSError:
            continue
    return found


def ensure_x_display(*, force: bool = False) -> tuple[str | None, str]:
    """Point ``DISPLAY``/``XAUTHORITY`` at a running X server.

    Returns ``(display, note)``, with display None when this machine is not
    running X at all - normal on a Wayland-only COSMIC box, where the Wayland
    resolver is the one that succeeds.
    """
    global _resolved, _resolved_note
    if _resolved is not None and not force:
        return _resolved, _resolved_note

    sockets = server_sockets()
    if not sockets:
        _resolved, _resolved_note = None, "no X server socket in /tmp/.X11-unix"
        return _resolved, _resolved_note

    current = os.environ.get("DISPLAY", "").strip()
    if current in sockets:
        # The environment is already right; only fill in an authority if needed.
        if not os.environ.get("XAUTHORITY"):
            for path in _authority_candidates():
                if os.path.exists(path):
                    os.environ["XAUTHORITY"] = path
                    break
        _resolved, _resolved_note = current, "inherited from the environment"
        return _resolved, _resolved_note

    authority = ""
    for path in _authority_candidates():
        if os.path.exists(path):
            authority = path
            break
    if not authority:
        # A socket is not a session.  On a Wayland machine there is an X socket
        # too - Xwayland's - and claiming it would send a display query to the
        # compositor's X server instead of reporting that this box has no X
        # session.  Without an authority file there is no way to connect anyway.
        _resolved, _resolved_note = None, (
            f"X socket(s) {', '.join(sockets)} present but no authority file; "
            "not claiming a display (this may be Xwayland on a Wayland session)"
        )
        return _resolved, _resolved_note

    chosen = sockets[0]
    os.environ["DISPLAY"] = chosen
    os.environ["XAUTHORITY"] = authority
    _resolved, _resolved_note = chosen, (
        f"was {current!r}, found {', '.join(sockets)} in /tmp/.X11-unix, authority {authority}"
    )
    _resolved = chosen
    return _resolved, _resolved_note


def x_display(*, force: bool = False) -> str | None:
    """The display to use, or None.  Sets the environment as a side effect."""
    return ensure_x_display(force=force)[0]
