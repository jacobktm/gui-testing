"""Pop!_OS 22.04 flavor (GNOME Shell)."""

from __future__ import annotations

from ..base import PlatformFlavor
from ..registry import register_flavor


@register_flavor
class Pop22Flavor(PlatformFlavor):
    name = "popos-22.04"
    matches = ["pop-22.04"]
    priority = 20
    family = "popos"
    min_version = (22, 0)
    max_version = (22, 99)

    def get_coord_source(self) -> tuple[int, int]:
        return (1920, 1080)

    def get_open_clicks(self) -> list[tuple[float, float]]:
        """Click the system menu / battery indicator."""
        from harness.gui import Coords
        return [(Coords.OPEN[0], Coords.OPEN[1])]

    def get_extra_clicks(self) -> list[tuple[float, float]]:
        """The system menu has a separate power/gear entry to expand."""
        from harness.gui import Coords
        return [(Coords.POP22_EXTRA[0], Coords.POP22_EXTRA[1])]

    def get_profile_coords(self, profile: str) -> tuple[float, float] | None:
        from harness.gui import Coords
        return Coords.POP22_PROFILES.get(profile)

    def get_graphics_coords(self, mode: str) -> tuple[float, float] | None:
        from harness.gui import Coords
        return Coords.POP22_GRAPHICS.get(mode)

    # Prompts for the two menus this flavor reads (power profile, graphics mode)
    # are written in the panel's own vocabulary, and name the bullet marker as
    # the only cue.  That is not a style choice.  In the artifacts of run
    # 20261210T213215Z-f2458f, the item cli.profile_reflected.balanced_to_battery
    # and gui.power_profile_transition.balanced_to_battery both failed with the
    # CLI on 'battery' and two visual reads saying 'balanced'.  The preserved
    # screenshots settle it: the panel reads "Battery Life / Balanced / High
    # Performance" and puts a bullet to the left of the chosen row - the CLI was
    # right, and the old prompt ("Which power profile is currently selected or
    # highlighted? ... 'performance', 'battery', or 'balanced'") offered a cue
    # that does not exist in this menu and a word, 'battery', that does not
    # appear in it.  The two reads agreed with each other because they were the
    # same misread question twice, and the verdict policy then called it a
    # product failure.  See docs/testing.md, "When Two Signals Disagree".
    def get_profile_prompt(self):
        from harness.llm.prompts import MARKER_SELECTION
        return MARKER_SELECTION.render(
            context="Pop!_OS 22.04 system menu (the panel under the battery icon)",
            item="power profile",
            labels="'Battery Life', 'Balanced', 'High Performance'",
            choices="'battery' for 'Battery Life', 'balanced' for 'Balanced', "
                    "or 'performance' for 'High Performance'",
        )

    def get_profile_expected(self) -> set[str]:
        return {"performance", "balanced", "battery", "battery saver", "batterysaver"}

    def get_graphics_prompt(self):
        from harness.llm.prompts import MARKER_SELECTION
        return MARKER_SELECTION.render(
            context="Pop!_OS 22.04 system menu (the panel under the battery icon)",
            item="graphics mode",
            labels="'Integrated Graphics', 'NVIDIA Graphics', 'Hybrid Graphics', "
                   "'Compute Graphics'",
            choices="'integrated', 'nvidia', 'hybrid' or 'compute'",
        )

    def supports_graphics_switching(self) -> bool:
        return True

    def get_click_delay(self) -> float:
        return 2.0

    def get_wait_after_clicks(self) -> float:
        return 5.0
