#!/usr/bin/env python3
"""Measure where a desktop's menu rows really are, and check the flavor's copy.

    python3 scripts/measure_menu_rows.py                    # profile rows
    python3 scripts/measure_menu_rows.py --y0 0.10 --y1 0.35 --step 0.005
    python3 scripts/measure_menu_rows.py --annotate /tmp/menu.png

Exit 0 when every coordinate the platform flavor stores for this desktop lands
inside a row that the machine confirmed; exit 1 when one does not, printing where
the rows actually are.  Read-only apart from clicking, and it puts the power
profile and the backlight back the way it found them.

Why this exists: `Coords` stores menu rows as fractions of the panel, and the
harness clicks them after `adjust_coords`, which can only correct an **aspect
ratio**.  A fraction of panel height says nothing about where a top-anchored menu
draws its third row: the same row sits at 0.206 of a 1920x1200 panel and lower on
a shorter one, so a value measured on one machine is a guess on another.  That is
how two GUI checks of the COSMIC run of 2026-12-11 came to fail: on that panel the
High Performance row answers from y 0.19 to 0.23, and the stored 0.24 falls in the
gap below it, while battery and balanced - measured correctly - passed.

So each click is judged by the daemon's own answer, not by a screenshot or a
model:

1. set the profile over the CLI to a known value,
2. open the menu with the same click path a run uses,
3. click one y,
4. read `system76-power profile` back - the same signal the GUI checks assert on.

A click only counts as hitting a row if it moved the profile **away from** the
value it started at, so each y is tried from two different starting profiles
(`battery` and `performance`).  Measuring from one reset only would make that
row's own band invisible: with the profile reset to balanced every miss reads
exactly like a hit on the Balanced row.

Run this on a machine that has never been measured - Pop!_OS 26.04, for instance -
before trusting any coordinate on it.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

# Same margin the run-start preflight uses for "a menu appeared".
MENU_CHANGE_THRESHOLD = 0.02

RESETS = ("battery", "performance")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--x", type=float, default=None,
                        help="column to click in the open menu (default: the flavor's)")
    parser.add_argument("--y0", type=float, default=0.10, help="first click-space y")
    parser.add_argument("--y1", type=float, default=0.35, help="last click-space y")
    parser.add_argument("--step", type=float, default=0.01, help="sweep step in click-space y")
    parser.add_argument("--restore", default="balanced",
                        help="profile to leave the machine in")
    parser.add_argument("--annotate", metavar="PNG",
                        help="also write a screenshot of the open menu with labelled grid lines")
    parser.add_argument("--allow-concurrent", action="store_true",
                        help="run even while a pytest.sh run holds its marker (it will see your clicks)")
    args = parser.parse_args(argv[1:])

    from harness.reboot.recovery import refuse_if_suite_running

    refuse_if_suite_running("measure_menu_rows", args.allow_concurrent)

    from harness.brightness import BrightnessHandler
    from harness.display import logical_resolution
    from harness.display.wayland import ensure_wayland_display
    from harness.display.x11 import ensure_x_display
    from harness.gui.coords import adjust_coords, get_display_resolution
    from harness.platform import detect_platform, get_flavor_for_os_id
    from harness.reboot.idle import disable_idle, restore_idle, save_idle_state
    from handlers.system76_power import System76Power
    from workflows.system76_power import System76PowerGUIWorkflow

    # A sweep takes tens of minutes of clicking, and a desktop left alone during
    # that time locks: on 2026-12-14 a second sweep of this panel reported every
    # stored coordinate as missing because the session had gone to its lock screen
    # between one measurement and the next.  A run gets this protection from
    # pytest.sh; a probe asked of the same desktop needs it too.
    save_idle_state()
    idle = disable_idle()
    print(f"idle/lock protection: applied {len(idle['applied'])}, "
          f"readback_ok={idle['readback_ok']}"
          + (f", errors={idle['errors']}" if idle.get("errors") else ""))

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
    print(f"os_id={info.os_id} flavor={flavor.name} coord_source={src} "
          f"panel(click space)={panel} logical={logical_resolution()}")

    clicks = flavor.get_open_clicks()
    if not clicks:
        print("FAIL: this flavor declares no click to open its power menu")
        return 1
    column = args.x if args.x is not None else adjust_coords(clicks[0], src, panel)[0]
    # Which output COSMIC actually normalizes this session's clicks against, discovered by
    # effect below rather than assumed from the display resolver.
    tray: dict[str, object] = {"output": None}

    handler = System76Power(artifacts=None)
    wf = System76PowerGUIWorkflow(artifacts=None)
    lights = BrightnessHandler()
    # A sweep that lands below the profile rows lands on the brightness slider,
    # and the panel keeps whatever that left: save it and put it back, or this
    # probe silently changes the starting point of every brightness check after it.
    saved_level = lights.save_state()
    print(f"brightness at start: {lights.current()}/{lights.maximum()} (saved to {saved_level})")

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

    def desktop_answers() -> tuple[bool, str]:
        """Does the open click actually draw a menu?

        A miss and a desktop that cannot be driven look identical in the sweep
        table: both say "profile unchanged".  On 2026-12-14 a second sweep of this
        panel reported every stored coordinate as missing because the session had
        gone to its lock screen between measurements - the clicks were reaching a
        lock screen, not a menu.  Decide that question before any row is judged, by
        comparing frames around the open click, in frame pixels.
        """
        from gui_preflight import changed_fraction, clicked_output_rect, image_size, menu_box
        from harness.screenshots import capture

        wf.driver.go_to((0.5, 0.5))
        wf.driver.click_at((0.5, 0.5))
        time.sleep(0.6)
        try:
            before = capture("/tmp/gui-testing-rows-before.png").path
        except Exception as exc:
            return False, f"cannot capture a frame: {exc}"
        if not wf.open_power_settings(None).success:
            return False, "open_power_settings reported failure"
        time.sleep(1.5)
        try:
            after = capture("/tmp/gui-testing-rows-after.png").path
        except Exception as exc:
            return False, f"cannot capture a frame: {exc}"
        dismiss()
        width, height = image_size(after)
        try:
            from harness.display.randr import cosmic_randr

            outputs = cosmic_randr()
        except Exception:
            outputs = []
        rect = clicked_output_rect(outputs, src, (width, height))
        box = menu_box(width, height, adjust_coords(clicks[0], src, panel),
                       click_width=(rect[2] - rect[0]) if rect else src[0], output_rect=rect)
        fraction = changed_fraction(before, after, box)
        if fraction >= MENU_CHANGE_THRESHOLD:
            from gui_preflight import output_rects

            names = {row[2]: row[0] for row in output_rects(outputs, (width, height))}
            tray["output"] = names.get(rect) if rect else f"the whole frame ({width}x{height})"
            return True, (
                f"changed fraction {fraction:.4f} in {box} (frames {width}x{height}, "
                f"click space {panel[0]}x{panel[1]}"
                + (f", clicked output {rect[:2]}..{rect[2:]}" if rect else "")
                + f", threshold {MENU_CHANGE_THRESHOLD})"
            )

        # The resolved click space says the menu cannot be there.  Ask the frames where it
        # is: on a multi-output COSMIC session COSMIC may normalize the click against an
        # output other than the one the display resolver reports (measured on the 26.04 box
        # on 2026-12-25: click space HDMI-A-1, menu drawn 1700 px away on eDP-1).  When it
        # does, this sweep is still valid - the clicks and the bands are normalized the same
        # way the compositor normalizes them - but the numbers belong to that output, and
        # saying so is the difference between a measurement and a coincidence.
        from gui_preflight import locate_effect

        rows, whole = locate_effect(outputs, (width, height), adjust_coords(clicks[0], src, panel),
                                    before, after)
        if rows and rows[0][3] >= MENU_CHANGE_THRESHOLD:
            name, out_rect, other_box, best = rows[0]
            tray["output"] = name
            return True, (
                f"the resolved click space {src} missed (fraction {fraction:.4f} in {box}), "
                f"but the click drew its menu on {name} (frame rect {out_rect[:2]}..{out_rect[2:]}): "
                f"fraction {best:.4f} in {other_box}, whole-frame {whole:.4f}. The bands measured "
                f"here belong to {name}, not to the output the display resolver named."
            )
        return False, (
            f"changed fraction {fraction:.4f} in {box} (frames {width}x{height}, "
            f"click space {panel[0]}x{panel[1]}"
            + (f", clicked output {rect[:2]}..{rect[2:]}" if rect else "")
            + f", threshold {MENU_CHANGE_THRESHOLD}; whole-frame {whole:.4f}"
        )

    answers, why = desktop_answers()
    print(f"desktop answers the open click: {answers} - {why}")
    if not answers:
        print("FAIL: the click that opens the menu changes nothing on screen, so no "
              "row can be judged from this state. A locked or unlocked-but-blank "
              "session, a panel that is not drawn, or input not reaching the "
              "compositor all look like this; the sweep would report every "
              "coordinate as missing, which would be a false verdict about the "
              "desktop rather than about the coordinates.")
        if saved_level:
            lights.restore_state(saved_level)
        restore_idle()
        return 2

    if args.annotate:
        if wf.open_power_settings(None).success:
            time.sleep(1.5)
            try:
                from harness.screenshots import capture

                shot = capture("/tmp/gui-testing-menu-open.png")
                from PIL import Image, ImageDraw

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
                print(f"annotated frame: {args.annotate} ({width}x{height} px, "
                      f"grid lines every 0.01 of the frame height)")
            except Exception as exc:
                print(f"note: no annotated frame: {exc}")
        dismiss()

    ys, y = [], args.y0
    while y <= args.y1 + 1e-9:
        ys.append(round(y, 4))
        y += args.step

    print(f"\nsweeping {len(ys)} clicks at x={column:.4f}, "
          f"each y tried from both {RESETS} profiles")
    print(f"{'click_y':>8}  {'from battery':>24}  {'from performance':>24}  row")
    bands: dict[str, list[float]] = {}
    brightness_moves: dict[float, int] = {}
    for cy in ys:
        cells, rows_hit = [], []
        for reset in RESETS:
            handler.switch_perf_profile(reset)
            time.sleep(1.2)
            if not wf.open_power_settings(None).success:
                cells.append(f"{reset}->(menu failed)")
                continue
            before = lights.current()
            tap((column, cy))
            dismiss()
            got = handler.get_perf_profile()
            after = lights.current()
            if after is not None and before is not None and after != before:
                brightness_moves[cy] = after - before
            # Only a move away from the starting profile proves the click landed
            # on a row; the same value could be a miss.
            if got and got != reset:
                rows_hit.append(got)
            cells.append(f"{reset}->{got}")
        for row in set(rows_hit):
            bands.setdefault(row, []).append(cy)
        verdict = ",".join(sorted(set(rows_hit))) if rows_hit else "(no row)"
        print(f"{cy:8.4f}  {cells[0]:>24}  {cells[1]:>24}  {verdict}")

    handler.switch_perf_profile(args.restore)
    restore_idle()
    print("idle/lock protection: restored")
    if saved_level:
        ok = lights.restore_state(saved_level)
        print(f"\nbrightness at end: {lights.current()}/{lights.maximum()} "
              f"({'restored' if ok else 'NOT restored'} from {saved_level})")

    print("\nmeasured bands (click-space y; 1.00 = the bottom of the click space):")
    if tray.get("output"):
        print(f"  measured on output: {tray['output']} - the output COSMIC normalized the open "
              f"click against, found by frame diff. A band is a fraction of THAT output: stored "
              f"coordinates for this desktop are only valid while the tray is drawn there.")
    for name, values in sorted(bands.items()):
        low, high = values[0], values[-1]
        center = (low + high) / 2
        print(f"  {name:14s} {low:.4f}..{high:.4f}  center {center:.4f} "
              f"({int(round(center * panel[1]))} px of a {panel[1]} px panel)")
    if brightness_moves:
        print("\ny where the backlight changed (the brightness slider): "
              + ", ".join(f"{y:+.2f}->{d:+d}" for y, d in sorted(brightness_moves.items())))

    print("\ncoordinates this flavor stores, checked against the bands:")
    bad = 0
    for state in ("battery", "balanced", "performance"):
        raw = flavor.get_profile_coords(state)
        if raw is None:
            print(f"  {state:14s} (no coordinate stored)")
            continue
        click = adjust_coords(raw, src, panel)
        band = bands.get(state)
        inside = click[1] in band if band else False
        where = f"{band[0]:.4f}..{band[-1]:.4f}" if band else "never reached"
        verdict = "in its row" if inside else "MISSES its row"
        print(f"  {state:14s} stored {raw} -> clicks y {click[1]:.4f}; "
              f"row measured at {where}: {verdict}")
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
