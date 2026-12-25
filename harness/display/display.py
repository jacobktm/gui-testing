try:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")

    from gi.repository import Gtk, Gdk, GLib
    _HAS_GI = True
except Exception:
    gi = None
    Gtk = None
    Gdk = None
    GLib = None
    _HAS_GI = False

__all__ = [
    "get_display",
    "get_display_index",
    "get_monitors",
    "monitor_index_for_geometry",
]


def _monitor_geometry(monitor):
    geom = monitor.get_geometry()
    return {
        "x": geom.x,
        "y": geom.y,
        "width": geom.width,
        "height": geom.height,
        "aspect_ratio": geom.width / geom.height,
        "scale": monitor.get_scale_factor(),
        "model": monitor.get_model() or "Unknown",
    }


def get_monitors():
    if not _HAS_GI or Gdk is None:
        return []
    try:
        from .wayland import ensure_wayland_display
        from .x11 import ensure_x_display

        ensure_wayland_display()
        ensure_x_display()
        display = Gdk.Display.get_default()
        if display is None:
            return []
        return [_monitor_geometry(display.get_monitor(i))
                for i in range(display.get_n_monitors())]
    except Exception:
        return []


def get_display():
    if not _HAS_GI or Gtk is None or Gdk is None or GLib is None:
        return {}
    geometry = {}

    from .wayland import ensure_wayland_display
    from .x11 import ensure_x_display

    ensure_wayland_display()
    ensure_x_display()

    def inspect():
        try:
            gdk_win = window.get_window()
            if not gdk_win:
                return True

            display = window.get_display()
            monitor = display.get_monitor_at_window(gdk_win)

            if monitor:
                geometry.update(_monitor_geometry(monitor))
                window.destroy()
                Gtk.main_quit()
                return False  # Stop GLib timeout
            return True  # Retry if compositor hasn't finished handshake
        except Exception:
            try:
                window.destroy()
                Gtk.main_quit()
            except Exception:
                pass
            return False

    try:
        window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        window.set_decorated(False)
        window.set_default_size(10, 10)
        window.connect("realize", lambda w: GLib.timeout_add(60, inspect))
        # 1500 ms, not the 250 ms this started with.  On COSMIC 26.04 the compositor can take longer than
        # 250 ms to finish mapping even a 10x10 window when the machine is busy, and when this gives up it
        # returns {} - which upstream shows up as "could not determine active display" and killed every
        # visual read of one GUI profile test (five attempts, every one, while a manual re-run of the exact
        # same call worked seconds later: a race, not a broken path - bundle 20261225T063640Z-4e05f3, item
        # gui.power_profile_detect, 2026-12-25).  The loop still polls every 60 ms and quits the moment the
        # monitor is known, so the raise costs time only on machines that would have failed anyway.
        GLib.timeout_add(1500, Gtk.main_quit)
        window.show_all()
        Gtk.main()
    except Exception:
        return {}

    return geometry


def monitor_index_for_geometry(monitors, geometry):
    if not geometry:
        return None

    target = (
        geometry.get("x"),
        geometry.get("y"),
        geometry.get("width"),
        geometry.get("height"),
    )
    for index, monitor in enumerate(monitors):
        candidate = (
            monitor.get("x"),
            monitor.get("y"),
            monitor.get("width"),
            monitor.get("height"),
        )
        if candidate == target:
            return index

    x = geometry.get("x")
    y = geometry.get("y")
    width = geometry.get("width")
    height = geometry.get("height")
    if None in (x, y, width, height):
        return None
    center_x = x + width / 2
    center_y = y + height / 2
    for index, monitor in enumerate(monitors):
        if (
            monitor["x"] <= center_x < monitor["x"] + monitor["width"]
            and monitor["y"] <= center_y < monitor["y"] + monitor["height"]
        ):
            return index
    return None


def get_display_index(monitors=None):
    if monitors is None:
        monitors = get_monitors()
    return monitor_index_for_geometry(monitors, get_display())
