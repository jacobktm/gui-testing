"""Output layout from `cosmic-randr`, and the per-output click conversion it implies.

Why this exists rather than a single width and height: the two COSMIC test boxes both have two
outputs, at **different scales**, and a screenshot is the whole logical union while `dotool`'s
`mouseto` normalises to one output.  Measured, same command, two machines:

    Pop!_OS 24.04 (.120, 2026-12-21)
        HDMI-A-1  Position 0,0     Scale 100%  mode 1920x1080  Xwayland primary: false
        eDP-1     Position 1920,0  Scale 200%  mode 3840x2400  Xwayland primary: true
        cosmic-screenshot frame -> 3840x1200

    Pop!_OS 26.04 (.235, 2026-12-21)
        HDMI-A-1  Position 0,0     Scale 100%  mode 2560x1440  Xwayland primary: true
        eDP-1     Position 2560,0  Scale 150%  mode 2560x1600  Xwayland primary: false
        cosmic-screenshot frame -> 4267x1440   (2560 + 2560/1.5 rounded, height max(1440, 1067))

A frame coordinate divided by the frame size therefore mis-aims every click.  Reproduced on the
24.04 box in the side project's runs/nav1: eight sidebar clicks changed 0-416 px each (hover
highlights) and the settings page never moved, because the aim (2450,445) became the fraction
(0.638,0.371) applied to eDP-1's 1920x1200, landing at frame (3145,445) - **695 px away**, in the
page content.  Converted through the output that contains the point, the same ten clicks moved the
page every time (runs/nav4: `active_page` changed on 10/10, 29k-80k px per click).

The frame is in **logical** pixels (mode divided by scale), and its origin is the minimum output
position, which is why positions are normalised here rather than used as absolute: the 26.04 box
has an output at `Position: 2560,0`, so a union computed without subtracting the minimum corner
would be 4267 wide for a single 1707-wide screen.

Frame coordinates in this module are always origin-relative: `frame_x = global_x - min_x`.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from typing import Iterable

__all__ = [
    "Output",
    "cosmic_randr",
    "parse_outputs",
    "enabled_outputs",
    "origin",
    "frame_size",
    "to_frame",
    "output_at",
    "to_norm",
    "layout_report",
    "strip_ansi",
]

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def strip_ansi(text: str) -> str:
    """`cosmic-randr` colourises its output even when piped.

    Measured: feeding its raw stdout to a line parser produced **zero** outputs, and every click was
    then refused as unreachable - a failure that looks like a desktop problem rather than a parse
    problem.  Stripping happens before the line-based parse below, on every read.
    """
    return _ANSI.sub("", text)


@dataclass(frozen=True)
class Output:
    """One connector as the compositor reports it."""

    name: str
    enabled: bool
    position: tuple[int, int]
    scale: float
    mode: tuple[int, int, float] | None
    xwayland_primary: bool

    @property
    def logical(self) -> tuple[int, int]:
        """The output's size in the frame's logical pixels.

        Rounded, not floored: the 26.04 box's 2560-wide panel at 150% contributes 1707 columns to a
        4267-wide frame, and flooring would make the computed union one column narrower than the
        screenshot it is meant to match.
        """
        if not self.mode:
            return (0, 0)
        scale = self.scale or 1.0
        return (round(self.mode[0] / scale), round(self.mode[1] / scale))

    def occupies(self, x: int, y: int, *, origin: tuple[int, int] = (0, 0)) -> bool:
        """Whether a frame point lies on this output, compared in the frame's own space.

        `cosmic-randr` reports positions in global compositor coordinates, but a screenshot starts
        at the minimum output position, so the offset and the point must be in the same space before
        they are compared.
        """
        left, top = self.position[0] - origin[0], self.position[1] - origin[1]
        width, height = self.logical
        return left <= x < left + width and top <= y < top + height


def parse_outputs(text: str) -> list[Output]:
    """`cosmic-randr list` text -> outputs.  Pure, so the real dumps are unit-testable."""
    outputs: list[Output] = []
    current: dict | None = None

    def commit() -> None:
        nonlocal current
        if current is not None:
            outputs.append(Output(
                name=current["name"],
                enabled=current["enabled"],
                position=current["position"] or (0, 0),
                scale=current["scale"] or 1.0,
                mode=current["mode"],
                xwayland_primary=bool(current["xwayland_primary"]),
            ))
        current = None

    for raw in strip_ansi(text).splitlines():
        line = raw.strip()
        if not line:
            continue
        header = re.match(r"^(\S+)\s+\((enabled|disabled)\)$", line)
        if header:
            commit()
            current = {"name": header.group(1), "enabled": header.group(2) == "enabled",
                       "position": None, "scale": None, "mode": None,
                       "xwayland_primary": False}
            continue
        if current is None:
            continue
        position = re.match(r"^Position:\s*(-?\d+)\s*,\s*(-?\d+)", line)
        if position:
            current["position"] = (int(position.group(1)), int(position.group(2)))
            continue
        scale = re.match(r"^Scale:\s*(\d+(?:\.\d+)?)\s*%", line)
        if scale:
            current["scale"] = float(scale.group(1)) / 100.0
            continue
        primary = re.match(r"^Xwayland primary:\s*(true|false)", line)
        if primary:
            current["xwayland_primary"] = primary.group(1) == "true"
            continue
        mode = re.match(r"^(\d+)x(\d+)\s*@\s*(\d+(?:\.\d+)?)(?:\s+Hz)?\s*\(current\)", line)
        if mode:
            current["mode"] = (int(mode.group(1)), int(mode.group(2)), float(mode.group(3)))
    commit()
    return outputs


def cosmic_randr(*, timeout: float = 8.0) -> list[Output]:
    """Ask the compositor.  Empty list means the session was unreachable, which callers must treat
    as "cannot aim", not as "no outputs"."""
    done = subprocess.run(["cosmic-randr", "list"], capture_output=True, text=True,
                          timeout=timeout)
    return parse_outputs(done.stdout or "")


def enabled_outputs(outputs: Iterable[Output]) -> list[Output]:
    return [output for output in outputs if output.enabled and output.logical != (0, 0)]


def origin(outputs: Iterable[Output]) -> tuple[int, int]:
    """The frame's origin: the minimum output position, which need not be (0, 0)."""
    live = enabled_outputs(outputs)
    if not live:
        return (0, 0)
    return (min(out.position[0] for out in live), min(out.position[1] for out in live))


def frame_size(outputs: Iterable[Output]) -> tuple[int, int]:
    """The size a compositor-wide screenshot has, from the layout alone.

    This is the check that turns a silent mis-aim into a visible one: a frame whose size disagrees
    with this number means the layout was read from a different session, or a mode changed
    mid-test.
    """
    live = enabled_outputs(outputs)
    if not live:
        return (0, 0)
    min_x, min_y = origin(outputs)
    return (max(out.position[0] + out.logical[0] for out in live) - min_x,
            max(out.position[1] + out.logical[1] for out in live) - min_y)


def to_frame(outputs: Iterable[Output], x: int, y: int) -> tuple[int, int]:
    """Global compositor coordinates (as `cosmic-randr` reports positions) to frame coordinates."""
    min_x, min_y = origin(outputs)
    return (x - min_x, y - min_y)


def output_at(outputs: Iterable[Output], x: int, y: int) -> Output | None:
    """The output an origin-relative frame point lies on.

    Positions come back from `cosmic-randr` in global compositor coordinates, while a screenshot is
    the union starting at the minimum position, so both are compared in the frame's own space:
    `output_offset = position - origin`.
    """
    min_x, min_y = origin(outputs)
    for output in enabled_outputs(outputs):
        offset = (output.position[0] - min_x, output.position[1] - min_y)
        width, height = output.logical
        if offset[0] <= x < offset[0] + width and offset[1] <= y < offset[1] + height:
            return output
    return None


def to_norm(outputs: Iterable[Output], x: int, y: int,
            *, target: Output | None = None) -> tuple[float, float, Output | None, bool]:
    """Frame pixels to the normalised pair `dotool`'s `mouseto` expects.

    `mouseto` takes a 0-1 pair interpreted against **one output**, not the frame - that is what the
    695 px miss above proves.  So the conversion subtracts that output's position and divides by its
    logical size, and the output is chosen as the one containing the point (override with
    ``target``).

    Returns ``(norm_x, norm_y, output, reachable)``.  ``reachable`` is False when the point is not
    on the chosen output: the caller must then say so rather than send the pair, because the same
    pair applied to a different output lands somewhere else entirely.  Which output `mouseto`
    interprets against is the desktop's focus decision, not ours; a harness that needs a point on
    another output has to make that output the target of the interaction (focus or move the window)
    and then convert through it.
    """
    live = enabled_outputs(outputs)
    if not live:
        return (0.0, 0.0, None, False)
    min_x, min_y = origin(outputs)
    chosen = target or output_at(outputs, x, y)
    if chosen is None:
        return (0.0, 0.0, None, False)
    width, height = chosen.logical
    if not chosen.enabled or width <= 0 or height <= 0:
        return (0.0, 0.0, chosen, False)
    point_x = x - (chosen.position[0] - min_x)
    point_y = y - (chosen.position[1] - min_y)
    reachable = 0 <= point_x < width and 0 <= point_y < height
    if not reachable:
        return (0.0, 0.0, chosen, False)
    return (point_x / width, point_y / height, chosen, True)


def layout_report(outputs: Iterable[Output], frame: tuple[int, int] | None = None) -> dict:
    """A JSON-friendly summary for the run bundle.

    An evidence bundle that does not record the layout its clicks were computed against cannot be
    reviewed after the fact, which is why this goes into the artifacts next to the captures.
    """
    live = enabled_outputs(outputs)
    computed = frame_size(outputs)
    return {
        "outputs": [{"name": out.name, "enabled": out.enabled, "position": list(out.position),
                     "scale": out.scale, "mode": list(out.mode) if out.mode else None,
                     "logical": list(out.logical), "xwayland_primary": out.xwayland_primary}
                    for out in outputs],
        "enabled_count": len(live),
        "origin": list(origin(outputs)),
        "frame_from_layout": list(computed),
        "frame_observed": list(frame) if frame else None,
        "frame_matches_layout": (list(computed) == list(frame)) if frame else None,
        "note": "clicks are converted through the output containing the point; a point on another "
                "output is reported unreachable rather than aimed at the wrong screen",
    }
