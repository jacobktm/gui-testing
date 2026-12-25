"""Pop!_OS 26.04 flavor (COSMIC, second generation).

Measured on the 26.04 lab box (10.17.91.235) on 2026-12-25 by clicking tray
icons and diffing frames - the icons have no names OCR can read, so they are
mapped by *what each click opens*, which is also the harness rule for unnamed
controls.  Two geometries matter and they are NOT the same:

* frames come back 4267x1440 (HDMI-A-1 2560x1440 at scale 1, NE160QDM
  1707x1067 at scale 2 beside it);
* `driver.click_at` normalizes against the **primary output** - the sweep
  resolved src=dst=(2560, 1440) - so norm 0.9627 is frame pixel 2465, not 4108.

The panel draws a tray segment at the right edge of every output, and the quick
menus hang off the segment on the primary (the battery-applet menu occupies
frame x 2200..2560, y 40..618).  The segment that clicks can reach is the
primary's, icons at frame x 2300..2550:

  battery applet  x 2463  -> the quick menu, 578 px tall: Battery / Balanced /
                              High Performance rows (a check beside the current
                              one), display + keyboard brightness sliders, a
                              discrete-GPU notice, "Power & Battery settings..."
  notification    x 2497  -> a 150 px Do-Not-Disturb style menu
  power button    x 2529  -> session-only menu (Settings... / Lock Screen /
                              Log Out / DND, screenshare, power icons)

Nothing at the x the 24.04 flavor uses opens a profile menu on this release:
0.955 lands left of the battery icon and toggles the short DND-style menu, which
is the "notification panel" every frame of the failed 26.04 power-suite run
(bundle 20261225T063640Z-4e05f3) showed - the checklist item is validated
through the **panel applet**, and on 26.04 the applet is the battery icon.

Row bands measured 2026-12-25 by the measure_menu_rows procedure - profile reset
over the CLI, menu opened with the click below, one y clicked, `system76-power
profile` read back, each y tried from `battery` AND `performance` so a miss
cannot look like a hit:

  Battery       0.090 .. 0.120   (center 0.105)
  Balanced      0.130 .. 0.150   (center 0.140)
  High Perform. 0.160 .. 0.190   (center 0.175)

with a dead/settings zone from 0.20 down to the sliders.
"""

from __future__ import annotations

from ..base import PlatformFlavor
from ..registry import register_flavor


@register_flavor
class Pop26Flavor(PlatformFlavor):
    name = "popos-26.04"
    matches = ["pop-26.04"]
    priority = 25
    family = "popos"
    min_version = (26, 0)
    max_version = (26, 99)

    def get_coord_source(self) -> tuple[int, int]:
        from .base import cosmic_coord_source

        return cosmic_coord_source()

    def get_open_clicks(self) -> list[tuple[float, float]]:
        # The battery-applet icon: norm 0.9627 of the primary output's 2560 px is
        # frame x 2463, measured by click+frame-diff on 2026-12-25 (the click
        # grows the 578 px menu holding the profile rows).  It is NOT the
        # power-button icon the name suggests: that one (frame x 2529) opens a
        # session-only menu with no profile rows.
        return [(0.9627, 0.0097)]

    def get_profile_coords(self, profile: str) -> tuple[float, float] | None:
        from harness.gui import Coords

        return Coords.POP_26.get(f"profile_{profile}")

    def get_profile_prompt(self):
        from harness.llm.prompts import SIMPLE_SELECTION

        return SIMPLE_SELECTION.render(
            item="power profile",
            choices="'performance', 'battery', or 'balanced'",
            extra_instructions="The menu labels are 'Battery', 'Balanced' and 'High Performance'; "
                               "the current one carries a check mark beside it.",
        )

    def get_profile_expected(self) -> set[str]:
        return {"performance", "balanced", "battery", "battery saver", "batterysaver"}

    def normalize_profile(self, value: str) -> str:
        value = str(value).lower()
        if value in ("power saver", "battery saver", "batterysaver", "powersaver"):
            return "battery"
        elif value == "high performance":
            return "performance"
        return value

    def supports_graphics_switching(self) -> bool:
        """No graphics-mode switcher in this applet.

        The quick menu carries a *notice* about the discrete GPU ("Discrete GPU
        is active and can reduce battery life"), not mode rows, so the GUI
        graphics transitions stay skipped, as on 24.04.  The CLI transitions are
        gated by hardware switchability and do run.
        """
        return False

    def get_click_delay(self) -> float:
        return 2.0

    def get_wait_after_clicks(self) -> float:
        return 6.0
