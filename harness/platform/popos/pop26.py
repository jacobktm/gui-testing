"""Pop!_OS 26.04 flavor (COSMIC, second generation).

Measured on the 26.04 lab box (10.17.91.235) on 2026-12-25 by clicking every tray
icon and diffing the frames — the tray icons have no names OCR can read, so they
were mapped by *what each click opens*, which is also the harness rule for
unnamed controls.  The frame is 4267x1440 (VP2771 2560x1440 at scale 1, NE160QDM
1707x1067 at scale 2 beside it) and the tray icons sit at x 3965..4243, y~14:

  battery applet  x 4108  -> the quick menu, 578 px tall: Battery / Balanced /
                              High Performance rows (a check beside the current
                              one), display + keyboard brightness sliders, a
                              discrete-GPU notice, "Power & Battery settings..."
  notification    x 4141/4175 -> a short (150 px) Do-Not-Disturb style menu
  power button    x 4209/4243 -> session-only menu (Settings... / Lock Screen /
                              Log Out / DND, screenshare, power icons)

Nothing at the x the 24.04 flavor uses (0.955 -> 4075 px on this layout) opens a
profile menu: that lands between the wifi and battery icons, and the short menu
it toggles is why the 26.04 power-suite run of 2026-12-25 (bundle
20261225T063640Z-4e05f3) shows a notification panel and no profiles at all —
the checklist item is validated through the **panel applet**, so the applet is
what this flavor has to open, and it is the battery icon that serves it here.

The y values below are provisional reads of the opened menu's rows and are being
re-measured by `scripts/measure_menu_rows.py` on this box before they are trusted;
the x 0.9627 column is measured (it is the located battery-icon centre).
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
        # The battery applet icon, located by set-of-mark + model on 2026-12-25
        # (SoM mark centres span x 3965..4243; the icon whose click grows a
        # 578 px menu with the profile rows sits at x 4108, y 14 of a 4267x1440
        # frame) and confirmed again by this file's first sweep.  It is NOT the
        # power-button icon the name suggests: that one opens a session-only
        # menu with no profile rows.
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
