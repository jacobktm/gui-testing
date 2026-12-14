"""Pop!_OS base flavor.

Used as the fallback for Pop!_OS versions without a dedicated flavor (for
example ``pop-25.04``).  It carries the behavior of the most recent release
(COSMIC-era) so a new release works out of the box; add a dedicated flavor
module only when that release actually differs.
"""

from __future__ import annotations

from ..base import PlatformFlavor
from ..registry import register_flavor


def cosmic_coord_source() -> tuple[int, int]:
    """The geometry COSMIC panel coordinates are fractions *of*.

    COSMIC lays the panel, its tray and the menus hanging off it out in logical
    pixels and scales the result, while a screenshot comes back at full physical
    resolution.  On the 24.04 test machine: a 3840x2400 panel at 200% scale, so
    the shell lives in a 1920x1200 space.  Measured there on 2026-12-11, the tray
    and the profile rows land correctly when the coordinate is used as a plain
    fraction of the panel and wrongly when it is aspect-transformed from a 16:9
    source: the click that should open the menu was computed at y=0.0063, the top
    edge of a ~48 px panel, instead of y=0.014 where the icons are.

    So this answers with what the machine actually says: the panel in the
    compositor's logical units (`logical_resolution()`, which divides by the
    scale only when the resolved geometry is the physical mode).  That makes
    `adjust_coords` a no-op on the machine the coordinates belong to, and a real
    transform on one whose aspect genuinely differs.
    A hardcoded (1920, 1080) here claimed a 16:9 provenance that the hardware
    contradicts, and that single wrong number is what mis-scaled every COSMIC
    click.
    """
    from harness.display import logical_resolution

    resolution = logical_resolution()
    if resolution:
        return resolution
    import sys

    print(
        "[cosmic_coord_source] display scale unknown; assuming 1920x1200 (16:10), "
        "the panel class these coordinates were measured on",
        file=sys.stderr,
        flush=True,
    )
    return (1920, 1200)


@register_flavor
class PopOSBaseFlavor(PlatformFlavor):
    name = "popos"
    matches = ["pop-"]
    priority = 1
    family = "popos"

    def get_coord_source(self) -> tuple[int, int]:
        return cosmic_coord_source()

    def get_open_clicks(self) -> list[tuple[float, float]]:
        from harness.gui import Coords
        return [(Coords.OPEN[0], Coords.OPEN[1])]

    def get_profile_coords(self, profile: str) -> tuple[float, float] | None:
        from harness.gui import Coords
        return Coords.POP_24.get(f"profile_{profile}")

    def get_profile_prompt(self):
        from harness.llm.prompts import SIMPLE_SELECTION
        return SIMPLE_SELECTION.render(
            item="power profile",
            choices="'performance', 'battery', or 'balanced'",
            extra_instructions="Power Saver is the same as 'battery'.",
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

    def get_graphics_prompt(self):
        from harness.llm.prompts import SINGLE_WORD_CHOICE
        return SINGLE_WORD_CHOICE.render(
            context="graphics settings",
            item="graphics mode",
            choices="'integrated', 'hybrid', 'compute', or 'nvidia'",
        )

    def get_graphics_expected(self) -> set[str]:
        return {"integrated", "hybrid", "compute", "nvidia"}

    def supports_graphics_switching(self) -> bool:
        # COSMIC-era releases do not expose graphics switching to the GUI.
        return False

    def get_click_delay(self) -> float:
        return 2.0

    def get_wait_after_clicks(self) -> float:
        return 6.0
