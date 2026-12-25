from __future__ import annotations

__all__ = ["Coords"]


class Coords:
    """Predictable normalized coordinates for known layouts."""

    OPEN = (0.955, 0.014)
    POP22_EXTRA = (0.955, 0.20)

    POP22_PROFILES = {
        "performance": (0.955, 0.6),
        "balanced": (0.955, 0.55),
        "battery": (0.955, 0.52),
    }
    POP22_GRAPHICS = {
        "compute": (0.955, 0.45),
        "hybrid": (0.955, 0.4),
        "nvidia": (0.955, 0.35),
        "integrated": (0.955, 0.3),
    }

    POP_24 = {
        "open_settings": OPEN,
        # Pop!_OS 24.04 (COSMIC) profile rows in the power menu, measured on the
        # 24.04 test machine on 2026-12-14 by scripts/measure_menu_rows.py: the
        # profile is reset over the CLI, the menu is opened with the click below,
        # one y is clicked, and `system76-power profile` is read back.  Each y was
        # tried from two starting profiles so a miss cannot look like a hit.
        # The rows occupy these bands of the click space (1920x1200 on that box,
        # a 3840x2400 panel at 200%):
        #
        #   Battery          0.100 .. 0.140   (144 px)
        #   Balanced         0.150 .. 0.180   (198 px)
        #   High Performance 0.190 .. 0.230   (252 px)
        #
        # and the brightness slider starts at 0.26.  These are band centres, not
        # edges: the values that were here before (0.13, 0.18, 0.24) were correct
        # for the first two only by landing near the bottom edge of their row, and
        # 0.24 is in the dead zone between High Performance and the slider - which
        # is how two GUI checks of the 2026-12-11 run failed while looking like the
        # product refusing High Performance.
        "profile_battery": (0.955, 0.12),
        "profile_balanced": (0.955, 0.165),
        "profile_performance": (0.955, 0.21),
    }
    POP_26 = {
        # Pop!_OS 26.04 (COSMIC) profile rows, in the menu the **battery applet**
        # opens (the power-button icon there opens a session-only menu).  Measured
        # on the box 2026-12-25 by the measure_menu_rows procedure - CLI reset to
        # `battery` AND to `performance`, one y clicked, `system76-power profile`
        # read back - the same procedure that produced POP_24's numbers:
        #
        #   Battery          0.090 .. 0.120
        #   Balanced         0.130 .. 0.150
        #   High Performance 0.160 .. 0.190   (0.20 down is the dead/settings zone)
        #
        # Click space here is the **primary output** (2560x1440) while frames come
        # back 4267 wide, so these fractions are of the primary; the battery-applet
        # icon is frame x 2463 = norm 0.962, and the menu hangs at frame x
        # 2200..2560 - see the pop26 flavor docstring.
        "open_settings": (0.9627, 0.0097),
        "profile_battery": (0.9627, 0.105),
        "profile_balanced": (0.9627, 0.140),
        "profile_performance": (0.9627, 0.175),
    }
    UBUNTU_26 = {
        "open_settings": OPEN,
        "extra_click": (0.875, 0.23),
        "profile_battery": (0.875, 0.325),
        "profile_balanced": (0.875, 0.39),
        "profile_performance": (0.875, 0.35),
    }
    UBUNTU_26_DISMISS = (0.1, 0.1)  # click outside twice or press esc

    POP_22 = {
        "open_settings": OPEN,
        "extra_click": POP22_EXTRA,
        **POP22_PROFILES,
        **{f"graphics_{k}": v for k, v in POP22_GRAPHICS.items()},
    }


# Cached display geometry (populated by get_display_resolution or early init).
_DISPLAY_GEOMETRY: dict | None = None

# How the last geometry was obtained ("gdk", "cosmic-randr", "xrandr"), for the
# run metadata: an evidence bundle that does not say what geometry its clicks
# were computed for cannot be reviewed.
LAST_GEOMETRY_SOURCE: str | None = None


class DisplayGeometryError(RuntimeError):
    """No display server could be reached, so the panel size is unknown."""

# NOTE: there is deliberately no per-release table of coordinate source
# resolutions here.  The flavor answers that question - `get_coord_source()` -
# so a release with no dedicated flavor (Pop!_OS 26.04, same COSMIC shell as
# 24.04) is not "missing an entry"; it inherits the family flavor's answer.


def cache_display_geometry(*, force: bool = False) -> dict | None:
    """Call get_display() and cache the result. Call this during setup.

    On resumed runs (after reboot), force=True re-runs get_display() even if
    cached, since the display may not have been ready on the first attempt.
    """
    global _DISPLAY_GEOMETRY
    if _DISPLAY_GEOMETRY is not None and not force:
        return _DISPLAY_GEOMETRY
    import os
    resumed = os.environ.get("GUI_TESTING_RESUMED") == "1"
    if resumed:
        force = True
    # Retry a few times in case the display isn't ready after boot.
    for attempt in range(5):
        try:
            from ..display.display import get_display
            geom = get_display()
            if geom and geom.get("width", 0) > 0 and geom.get("height", 0) > 0:
                _DISPLAY_GEOMETRY = geom
                return geom
        except Exception:
            pass
        import time
        time.sleep(2)
    return _DISPLAY_GEOMETRY


def get_display_resolution() -> tuple[int, int]:
    """Return (width, height) of the primary display.

    Raises `DisplayGeometryError` when no display server could be reached.  The
    previous behaviour was ``return (1920, 1080)``, and that is the worst possible
    answer: the caller then scales a click layout for a panel it never measured.
    Measured on the Pop!_OS 24.04/COSMIC box on 2026-12-11, launched over ssh with
    no ``WAYLAND_DISPLAY`` in the environment: the fallback reported 1920x1080 for
    a 3840x2400 (16:10) eDP panel, so the right-anchored tray coordinates were
    off by half the panel width and the GUI checks failed on a healthy desktop.
    """
    global _DISPLAY_GEOMETRY, LAST_GEOMETRY_SOURCE
    # A session has to be located before anything asks the display server: GDK,
    # cosmic-randr and xrandr all resolve it from the environment, and a run
    # started from ssh has no session environment.  Each resolver only sets
    # variables when it finds a server, so on either desktop the other is a no-op.
    try:
        from ..display.wayland import ensure_wayland_display

        ensure_wayland_display()
    except Exception:
        pass
    try:
        from ..display.x11 import ensure_x_display

        ensure_x_display()
    except Exception:
        pass
    # Use cached geometry if available.
    if _DISPLAY_GEOMETRY is not None:
        w = _DISPLAY_GEOMETRY.get("width", 0)
        h = _DISPLAY_GEOMETRY.get("height", 0)
        if w > 0 and h > 0:
            return (w, h)
    # Try to populate cache.
    geom = cache_display_geometry()
    if geom is not None:
        LAST_GEOMETRY_SOURCE = "gdk"
        return (geom["width"], geom["height"])
    # Try cosmic-randr.
    try:
        import subprocess, re
        result = subprocess.run(
            ["cosmic-randr", "list"], capture_output=True, text=True, timeout=5
        )
        ansi_re = re.compile(r'\x1b\[[0-9;]*m')
        clean = ansi_re.sub('', result.stdout)
        lines = clean.splitlines()
        current_display_pos = None
        current_mode = None
        primary_mode = None
        primary_found = False
        for line in lines:
            if not line.startswith(" ") and not line.startswith("\t") and line.strip() and "(" in line:
                if current_display_pos == (0, 0) and current_mode:
                    primary_mode = current_mode
                    primary_found = True
                current_display_pos = None
                current_mode = None
                continue
            stripped = line.strip()
            if stripped.startswith("Position:"):
                parts = stripped.split(":", 1)[1].strip().split(",")
                if len(parts) == 2:
                    try:
                        current_display_pos = (int(parts[0]), int(parts[1]))
                    except ValueError:
                        pass
            elif "current" in stripped:
                res = stripped.split()[0] if stripped.split() else ""
                res = re.sub(r'\x1b\[[0-9;]*m', '', res)
                if "x" in res:
                    try:
                        w, h = res.split("x")
                        current_mode = (int(w), int(h))
                    except ValueError:
                        pass
        if not primary_found and current_display_pos == (0, 0) and current_mode:
            primary_mode = current_mode
            primary_found = True
        if primary_mode is not None:
            LAST_GEOMETRY_SOURCE = "cosmic-randr"
            return primary_mode
    except Exception:
        pass
    # Try xrandr.
    try:
        import subprocess
        result = subprocess.run(
            ["xrandr"], capture_output=True, text=True, timeout=5
        )
        for line in result.stdout.splitlines():
            if "*" in line:
                parts = line.strip().split()
                if parts:
                    res = parts[0]
                    if "x" in res:
                        w, h = res.split("x")
                        w, h = int(w), int(h)
                        if w > 0 and h > 0:
                            LAST_GEOMETRY_SOURCE = "xrandr"
                            return (w, h)
    except Exception:
        pass
    # Try GTK/GDK monitors.
    try:
        from ..display import get_monitors
        monitors = get_monitors()
        if monitors:
            primary = None
            for m in monitors:
                if m.get("x", -1) == 0 and m.get("y", -1) == 0:
                    primary = m
                    break
            if primary is None:
                primary = monitors[0]
            if primary.get("width", 0) > 0 and primary.get("height", 0) > 0:
                LAST_GEOMETRY_SOURCE = "gdk-monitors"
                return (primary["width"], primary["height"])
    except Exception:
        pass
    # Fallback: no display server answered.  Do not invent a resolution.
    try:
        from ..display.wayland import ensure_wayland_display

        _, note = ensure_wayland_display()
    except Exception as exc:  # pragma: no cover - diagnostic path only
        note = f"wayland probe unavailable: {exc}"
    raise DisplayGeometryError(
        "could not determine the display geometry: cosmic-randr, xrandr and GDK "
        f"all failed (wayland: {note}). A run driven over ssh has no session "
        "environment; without a display server the harness cannot know the panel "
        "size, and clicking anyway produces failures that look like the desktop's."
    )

def adjust_coords(
    coords: tuple[float, float],
    src: tuple[int, int],
    dst: tuple[int, int] | None = None,
) -> tuple[float, float]:
    """Adjust normalized coordinates from source resolution to destination.

    Normalized coords are percentages of the display. Same aspect ratio = same percentages
    regardless of resolution. Different aspect ratios require transformation of both axes.
    """
    if dst is None:
        dst = get_display_resolution()
    src_w, src_h = src
    dst_w, dst_h = dst
    if src_w == dst_w and src_h == dst_h:
        return coords
    x, y = coords
    from math import gcd

    g1 = gcd(src_w, src_h)
    g2 = gcd(dst_w, dst_h)
    src_ar = (src_w // g1, src_h // g1)
    dst_ar = (dst_w // g2, dst_h // g2)

    def _same_ar(a, b):
        if a == b:
            return True
        try:
            return abs((a[0]/a[1]) - (b[0]/b[1])) < 0.001
        except Exception:
            return False

    # Same aspect ratio - normalized coords unchanged regardless of resolution
    if _same_ar(src_ar, dst_ar):
        return (x, y)

    # Different aspect ratios
    def _is_169(ar):
        return abs(ar[0]/ar[1] - 16/9) < 0.001
    def _is_1610(ar):
        return abs(ar[0]/ar[1] - 16/10) < 0.001 or abs(ar[0]/ar[1] - 8/5) < 0.001

    # Common case: 16:9 <-> 16:10
    if (_is_169(src_ar) and _is_1610(dst_ar)) or (_is_1610(src_ar) and _is_169(dst_ar)):
        py = y * src_h
        # UI elements anchored to right edge need offset-from-right to remain stable
        if x > 0.85:  # right-anchored (tray icons, menus on right)
            offset_right_norm = 1 - x
            # Keep pixel offset from right edge constant
            pixel_offset = offset_right_norm * src_w
            nx = 1 - (pixel_offset / dst_w)
            return (nx, py / dst_h)
        return (x, py / dst_h)

    # Ultrawide or other aspect ratios - both axes need transformation
    # Convert from source normalized space to destination normalized space
    src_ar_ratio = src_ar[0] / src_ar[1]
    dst_ar_ratio = dst_ar[0] / dst_ar[1]
    
    # Scale based on aspect ratio change
    # If going from 16:9 to 21:9 (wider), horizontal positions need adjustment
    aspect_scale = src_ar_ratio / dst_ar_ratio
    
    # For ultrawides, we need to scale x
    # This maintains relative positioning in the transformed coordinate space
    nx = x * aspect_scale
    # Adjust y as well for completeness
    ny = y  # often y is less affected, but better to be consistent
    
    # Alternative approach: treat as scaling from pixel space
    px = x * src_w
    py = y * src_h
    nx = px / dst_w
    ny = py / dst_h
    
    # Clamp to reasonable range
    if nx < 0 or nx > 1.5 or ny < 0 or ny > 1.5:  # allow slight overflow for ultrawides
        # Fallback to aspect-corrected scaling
        nx = x * aspect_scale
        ny = y
    
    return (max(0, min(1.5, nx)), max(0, min(1, ny)))
