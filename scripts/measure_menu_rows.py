#!/usr/bin/env python3
"""Measure where a desktop's menu rows really are, and check the flavor's copy.

    python3 scripts/measure_menu_rows.py                    # profile rows
    python3 scripts/measure_menu_rows.py --y0 0.10 --y1 0.35 --step 0.005
    python3 scripts/measure_menu_rows.py --annotate /tmp/menu.png

Exit 0 when every coordinate the platform flavor stores for this desktop lands
inside a row that the machine confirmed; exit 1 when one does not, printing where
the rows actually are.  Read-only apart from clicking and resetting the power
profile, which it restores to ``--reset`` (default ``balanced``) at the end.

Why this exists: `Coords` stores menu rows as fractions of the panel, and the
harness clicks them after `adjust_coords`, which can only correct an **aspect
ratio**.  A fraction of panel height says nothing about where a top-anchored menu
draws its third row: the same row sits at 0.206 of a 1920x1200 panel and lower on
a shorter one, so a value measured on one machine is a guess on another.  That is
how two GUI checks of the COSMIC run of 2026-12-11 came to fail: the row for
High Performance is at y~0.21 on that panel, and 0.24 falls in the gap below it,
while battery and balanced - measured correctly - passed.

So each click is judged by the daemon's own answer, not by a screenshot or a
model: reset the profile over the CLI, open the menu with the production click
path, click one y, read `system76-power profile` back.  A row that moved the
profile is a row.  Run this on a machine that has never been measured - Pop!_OS
26.04, for instance - before trusting any coordinate on it.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--x", type=float, default=None,
                        help="column to click in the open menu (default: the flavor's)")
    parser.add_argument("--y0", type=float, default=0.10, help="first click-space y")
    parser.add_argument("--y1", type=float, default=0.35, help="last click-space y")
    parser.add_argument("--step", type=float, default=0.01, help="sweep step in click-space y")
    parser.add_argument("--reset", default="balanced",
                        help="profile to set before each click, and at the end")
    parser.add_argument("--annotate", metavar="PNG",
                        help="also write a screenshot of the open menu with labelled grid lines")
    args = parser.parse_args(argv[1:])

    from harness.display.wayland import ensure_wayland_display, logical_resolution
    from harness.display.x11 import ensure_x_display
    from harness.gui.coords import adjust_coords, get_display_resolution
    from harness.platform import detect_platform, get_flavor_for_os_id

    display, note = ensure_wayland_display()
    xdisplay, xnote = ensure_x_display()
    print(f"wayland: {display or 'none'} ({note})")
    print(f"x11: {xdisplay or 'none'} ({xnote})")
    try:
        panel = get_display_resolution()
    except Exception as exc:
        print(f"FAIL: {exc}")
        return 1
    info = detect_platform()
    flavor = get_flavor_for_os_id(info.os_id, info)
    src = flavor.get_coord_source()
    print(f"os_id={info.os_id} flavor={flavor.name} coord_source={src} panel(click space)={panel}")
    print(f"logical panel: {logical_resolution()}")

    clicks = flavor.get_open_clicks()
    if not clicks:
        print("FAIL: this flavor declares no click to open its power menu")
        return 1
    open_click = adjust_coords(clicks[0], src, panel)
    column = args.x if args.x is not None else adjust_coords(clicks[0], src, panel)[0]

    from handlers.system76_power import System76Power
    from workflows.system76_power import System76PowerGUIWorkflow

    handler = System76Power(artifacts=None)
    wf = System76PowerGUIWorkflow(artifacts=None)

    def profile() -> str | None:
        # The daemon's own answer: `system76-power profile` prints several
        # sections, the profile being the first line ("Power Profile: Balanced").
        return handler.get_perf_profile()

    def tap(point) -> None:
        wf.driver.click_at(point)
        time.sleep(1.0)
        wf.driver.click_at(point)
        time.sleep(1.0)

    def dismiss() -> None:
        wf.dismiss_menus()
        wf.driver.go_to((0.5, 0.5))
        wf.driver.click_at((0.5, 0.5))
        time.sleep(0.6)

    if args.annotate:
        res = wf.open_power_settings(None)
        if res.success:
            time.sleep(1.5)
            try:
                from harness.screenshots import capture
                from PIL import Image, ImageDraw

                shot = capture("/tmp/gui-testing-menu-open.png")
                image = Image.open(shot.path).convert("RGB")
                width, height = image.size
                draw = ImageDraw.Draw(image)
                for i in range(2, 71):
                    frac = i / 100.0
                    y = int(frac * height)
                    major = i % 5 == 0
                    draw.line([(0, y), (width, y)], fill=(255, 0, 0) if major else (0, 200, 255),
                              width=2 if major else 1)
                    if major:
                        draw.text((6, y + 3), f"y={frac:.2f}", fill=(255, 255, 0))
                image.save(args.annotate)
                print(f"annotated frame: {args.annotate} ({width}x{height} px)")
            except Exception as exc:
                print(f"note: no annotated frame: {exc}")
        dismiss()

    ys, y = [], args.y0
    while y <= args.y1 + 1e-9:
        ys.append(round(y, 4))
        y += args.step

    print(f"\nsweeping {len(ys)} clicks at x={column:.4f}, profile reset to {args.reset!r} each time")
    print(f"{'click_y':>9} {'logical px':>11}  profile after click")
    bands: dict[str, list[float]] = {}
    for cy in ys:
        handler.switch_perf_profile(args.reset)
        time.sleep(1.2)
        res = wf.open_power_settings(None)
        if not res.success:
            print(f"{cy:9.4f} {'-':>11}  menu did not open: {res.summary}")
            continue
        tap((column, cy))
        dismiss()
        got = profile()
        print(f"{cy:9.4f} {int(cy * panel[1]):>11}  {got}")
        bands.setdefault(str(got), []).append(cy)
    handler.switch_perf_profile(args.reset)

    print("\nmeasured bands (click-space y, and the same as a fraction of the coordinate source):")
    for name, values in sorted(bands.items()):
        low, high = values[0], values[-1]
        print(f"  {name:14s} {low:.4f}..{high:.4f}  (center {(low + high) / 2:.4f}, "
              f"{int((low + high) / 2 * panel[1])} px of a {panel[1]} px panel)")

    print("\ncoordinates this flavor stores, checked against the bands:")
    bad = 0
    for state in ("battery", "balanced", "performance"):
        raw = flavor.get_profile_coords(state)
        if raw is None:
            print(f"  {state:14s} (no coordinate stored)")
            continue
        click = adjust_coords(raw, src, panel)
        inside = click[1] in bands.get(state, [])
        band = bands.get(state)
        where = f"{band[0]:.4f}..{band[-1]:.4f}" if band else "never reached"
        verdict = "in its row" if inside else "MISSES its row"
        print(f"  {state:14s} stored {raw} -> clicks {click[1]:.4f}; row at {where}: {verdict}")
        if not inside:
            bad += 1
    if bad:
        print(f"\nFAIL: {bad} stored coordinate(s) do not land on the row they name.")
        print("Set them to the band centers printed above.")
        return 1
    print("\nOK: every stored coordinate lands on a row the machine confirmed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
