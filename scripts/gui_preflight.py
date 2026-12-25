#!/usr/bin/env python3
"""Ask the desktop, before a run starts, whether it can be driven at all.

    python3 scripts/gui_preflight.py [--threshold 0.02] [--allow-locked]

Exit 0 when clicking the platform flavor's "open" coordinate changes the region
below it - a menu appeared - and 1 when nothing changed, with the reasons that
produce that result spelled out.

This exists because the alternative is discovering it from 30 failing GUI items.
On 2026-12-11 a Pop!_OS 24.04 machine was prepared, probed and clicked at for the
better part of an hour while every probe read "nothing happened": the session was
at its **lock screen**.  Nothing in the harness could see that.  `loginctl`
reported `LockedHint=no` even after locking the session deliberately with
`loginctl lock-session`, `cosmic-idle` owns `org.freedesktop.ScreenSaver` but
implements only `Inhibit`/`UnInhibit` (no `GetActive`), and a screenshot of a
locked COSMIC session has no panel in it at all - it looks, to code that only
looks for a menu, like a desktop with no menu.  A click that produces no change
is the signal that works, and it costs one capture and one click.

It also catches the neighbouring failures, which are otherwise identical in
effect: input injection not reaching the compositor, no Wayland socket found, no
display geometry resolved, or an open coordinate that belongs to another release.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def image_size(path: str) -> tuple[int, int]:
    """Pixels in a captured frame - which is not always the panel's click space."""
    from PIL import Image

    with Image.open(path) as image:
        return image.size


def changed_fraction(path_a: str, path_b: str, box: tuple[int, int, int, int]) -> float:
    """Fraction of pixels inside `box` that differ between two frames."""
    from PIL import Image, ImageChops

    a = Image.open(path_a).convert("L").crop(box)
    b = Image.open(path_b).convert("L").crop(box)
    hist = ImageChops.difference(a, b).histogram()
    total = sum(hist)
    if not total:
        return 0.0
    lit = sum(count for value, count in enumerate(hist) if value > 12)
    return lit / total


def menu_box(width: int, height: int, click: tuple[float, float],
             click_width: int | None = None,
             output_rect: tuple[int, int, int, int] | None = None) -> tuple[int, int, int, int]:
    """The region a menu opened from `click` would cover, in **frame pixels**.

    Anchored at the click and extending down and to the left, because both
    desktops this harness drives hang their quick menus off a top-right tray.

    ``width``/``height`` must be the dimensions of the frames being compared, not
    the resolved display geometry: on a panel with a compositor scale the two
    differ.  The COSMIC box of 2026-12-14 resolves 1920x1200 click space and
    captures 3840x2400 frames, so a box built from the geometry sat in the empty
    desktop to the left of the menu and measured 0.0000 changed - a false
    "desktop cannot be driven" that aborted a run whose desktop was working.
    Normalized click coordinates are fractions of the output, so scaling them by
    the frame's own size is correct at any scale **for a box with one output**.

    ``click_width``/``output_rect`` cover the multi-output case, measured on both
    COSMIC boxes on 2026-12-25.  A COSMIC screenshot is the *logical union* of the
    enabled outputs while a normalized click is a fraction of **one** output - the
    one the geometry resolver reports, at the frame's origin - so scaling the
    click by the frame width lands the box on another output entirely.  On the
    26.04 box (frame 4267, click space 2560) that put the box at 2913..4267 while
    the menu grew at 2200..2560; on the 24.04 box with a second monitor attached
    (frame 3840 = two 1920-wide outputs, click space 1920) it put the box at
    2591..3840 while the menu grew at 1560..1920.  Both read as changed fraction
    ~0.0001, i.e. "the desktop did not respond", for a desktop whose menu was
    demonstrably opening.  Pass the clicked output's rect (from `cosmic-randr`,
    in frame pixels) and the box follows the click home.
    """
    left, _top, right, _bottom = output_rect if output_rect else (0, 0, width, height)
    base = click_width if click_width else (right - left)
    x0 = max(left, int(left + (click[0] - 0.28) * base))
    y0 = max(0, int(click[1] * height))
    x1 = right
    y1 = min(height, int(y0 + 0.42 * height))
    return (x0, y0, x1, y1)


def clicked_output_rect(outputs, click_space: tuple[int, int],
                        frame_size: tuple[int, int]) -> tuple[int, int, int, int] | None:
    """The rect, in frame pixels, of the output a normalized click belongs to.

    Returns None when the frame is NOT the logical union of the enabled outputs -
    which is what a single scaled output looks like (the 24.04 panel of 2026-12-14:
    one output, logical 1920x1200, captured 3840x2400).  In that case the old rule
    - the click is a fraction of the whole frame - is right, and this says so by
    returning nothing.

    With two or more outputs a COSMIC frame IS the logical union (26.04: 2560+1707
    = 4267 x 1440; 24.04 with its second monitor: 1920+1920 = 3840 x 1200), so each
    output's rect is its position minus the frame origin, in logical pixels 1:1
    with the frame, and the click belongs to the output the geometry resolver
    reported.

    `click_space` is the flavor's **coordinate space** (`flavor.get_coord_source()`,
    the logical size clicks are normalized against), not whatever
    `get_display_resolution()` happened to return: measured on the 24.04 box on
    2026-12-25 with the eDP at the layout origin, the resolver answered 3840x2400 -
    that output's physical mode - while clicks normalize against 1920x1200.  Both
    are matched here so either can name the output.
    """
    from harness.display.randr import enabled_outputs, origin

    live = enabled_outputs(outputs)
    if len(live) < 2:
        return None
    o = origin(live)
    union_w = max(out.position[0] + out.logical[0] for out in live) - o[0]
    union_h = max(out.position[1] + out.logical[1] for out in live) - o[1]
    if (union_w, union_h) != tuple(frame_size):
        return None
    space = tuple(click_space)
    clicked = next((out for out in live
                    if out.logical == space
                    or (out.mode and (out.mode[0], out.mode[1]) == space)), live[0])
    left, top = clicked.position[0] - o[0], clicked.position[1] - o[1]
    return (left, top, left + clicked.logical[0], top + clicked.logical[1])


def layout_note(outputs, click_space: tuple[int, int],
                frame_size: tuple[int, int]) -> str:
    """What the frame actually is, in one honest line.

    The preflight used to print `frames: 3840x1200 px = 1920x1080 click space at
    2.0x scale` for a frame that is not a scaled single output at all but two
    outputs side by side, and that single wrong line is what made an unresponsive
    box look like the only possible diagnosis.
    """
    from harness.display.randr import enabled_outputs, origin

    live = enabled_outputs(outputs)
    if not live:
        return f"frames: {frame_size[0]}x{frame_size[1]} px (cosmic-randr gave no outputs)"
    o = origin(live)
    parts = ", ".join(
        f"{out.name} {out.logical[0]}x{out.logical[1]} (mode {out.mode[0]}x{out.mode[1]}) "
        f"@ {out.position[0] - o[0]},{out.position[1] - o[1]} scale {out.scale:g}"
        for out in live)
    union = (max(out.position[0] + out.logical[0] for out in live) - o[0],
             max(out.position[1] + out.logical[1] for out in live) - o[1])
    if len(live) > 1 and union == tuple(frame_size):
        return (f"frames: {frame_size[0]}x{frame_size[1]} px = the LOGICAL UNION of "
                f"{len(live)} outputs [{parts}]; clicks are fractions of one output "
                f"({click_space[0]}x{click_space[1]}), not of the frame")
    return (f"frames: {frame_size[0]}x{frame_size[1]} px = {click_space[0]}x{click_space[1]} "
            f"click space at {frame_size[0] / max(1, click_space[0]):.1f}x scale [{parts}]")


def output_rects(outputs, frame_size: tuple[int, int]):
    """[(name, logical size, rect in frame pixels)] for every enabled output."""
    from harness.display.randr import enabled_outputs, origin

    live = enabled_outputs(outputs)
    if not live:
        return []
    o = origin(live)
    rows = []
    for out in live:
        left, top = out.position[0] - o[0], out.position[1] - o[1]
        rows.append((out.name, out.logical, (left, top, left + out.logical[0], top + out.logical[1])))
    return rows


def locate_effect(outputs, frame_size, target, before, after):
    """Where a click's visible effect really is, measured by frame diff, per output.

    Returns [(output name, frame rect, menu box measured for it, changed fraction)] best first, plus
    the whole-frame fraction.  Why this exists, measured on the 26.04 box on 2026-12-25: the run
    resolved the click space as HDMI-A-1 (2560x1440, the output at the layout origin) and reported
    `changed fraction 0.0000` in HDMI's menu box - "the desktop did not respond" - while the very same
    pair of frames showed a 359 px menu at frame x 3908..4267 and an applet-icon highlight at
    4190..4229, both on **eDP-1**, whose logical size is 1707x1067.  COSMIC normalizes a click against
    one output, and which output that is can change between sessions on the same arrangement, so a
    resolved click space is a hypothesis.  This turns the hypothesis into a measurement instead of
    leaving the operator to diff frames by hand, which is what it took to find it.
    """
    import cv2

    from harness.gui.framediff import changed

    a, b = cv2.imread(str(before)), cv2.imread(str(after))
    if a is None or b is None:
        return [], 0.0
    _pixels, boxes = changed(a, b)
    whole = changed_fraction(before, after, (0, 0, frame_size[0], frame_size[1]))
    rows = []
    for name, _logical, rect in output_rects(outputs, frame_size):
        box = menu_box(frame_size[0], frame_size[1], target,
                       click_width=rect[2] - rect[0], output_rect=rect)
        rows.append((name, rect, box, changed_fraction(before, after, box)))
    rows.sort(key=lambda row: -row[3])
    return rows, whole


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--threshold", type=float, default=0.02,
                        help="changed-pixel fraction that counts as a menu appearing")
    parser.add_argument("--allow-locked", action="store_true",
                        help="warn instead of failing when nothing changed")
    parser.add_argument("--allow-concurrent", action="store_true",
                        help="run even while a pytest.sh run holds its marker (it will see your clicks)")
    parser.add_argument("--shot-dir", default=os.environ.get("GUI_TESTING_SCRATCH") or "/tmp",
                        help="where the two probe frames go")
    args = parser.parse_args(argv[1:])

    from harness.reboot.recovery import refuse_if_suite_running

    refuse_if_suite_running("gui_preflight", args.allow_concurrent)

    from harness.display.wayland import ensure_wayland_display
    from harness.display.x11 import ensure_x_display

    display, note = ensure_wayland_display()
    xdisplay, xnote = ensure_x_display()
    print(f"wayland: {display or 'none'} ({note})")
    print(f"x11: {xdisplay or 'none'} ({xnote})")

    from harness.gui.coords import DisplayGeometryError, adjust_coords, get_display_resolution

    try:
        width, height = get_display_resolution()
    except DisplayGeometryError as exc:
        print(f"FAIL: {exc}")
        return 1
    print(f"geometry: {width}x{height}")

    from harness.platform import detect_platform, get_flavor_for_os_id

    info = detect_platform()
    flavor = get_flavor_for_os_id(info.os_id, info)
    src = flavor.get_coord_source()
    clicks = flavor.get_open_clicks()
    print(f"platform: os_id={info.os_id} flavor={flavor.name} coord_source={src} open_clicks={clicks}")
    if not clicks:
        print("FAIL: the flavor declares no click to open its power surface")
        return 1

    from harness.dotool import click as dt_click, mouseto
    from harness.screenshots.screenshot import ScreenshotError, capture

    shot_dir = Path(args.shot_dir)
    shot_dir.mkdir(parents=True, exist_ok=True)
    try:
        before = capture(shot_dir / "gui-preflight-before.png").path
    except ScreenshotError as exc:
        print(f"FAIL: cannot capture a frame: {exc}")
        return 1
    frame_width, frame_height = image_size(before)
    try:
        from harness.display.randr import cosmic_randr

        outputs = cosmic_randr()
    except Exception as exc:
        outputs = []
        print(f"cosmic-randr unavailable: {exc}")
    if outputs:
        print(layout_note(outputs, src, (frame_width, frame_height)))
    elif (frame_width, frame_height) != (width, height):
        print(f"frames: {frame_width}x{frame_height} px "
              f"= {width}x{height} click space at {frame_width / width:.1f}x scale")
    rect = clicked_output_rect(outputs, src, (frame_width, frame_height))
    if rect:
        print(f"the click belongs to the output at frame {rect[:2]}..{rect[2:]}: "
              f"that is where a menu can appear")

    def tap(nx: float, ny: float) -> None:
        mouseto((nx, ny))
        time.sleep(0.3)
        dt_click("left")
        time.sleep(0.4)

    # Two center clicks first: a menu left open by an earlier interaction would
    # otherwise be closed by this click and read as "nothing happened".
    tap(0.5, 0.5)
    time.sleep(0.5)
    tap(0.5, 0.5)
    time.sleep(1.0)

    target = adjust_coords(clicks[0], src, (width, height))
    tap(*target)
    time.sleep(1.5)
    after = capture(shot_dir / "gui-preflight-after.png").path

    box = menu_box(frame_width, frame_height, target,
                   click_width=(rect[2] - rect[0]) if rect else None, output_rect=rect)
    fraction = changed_fraction(before, after, box)
    tap(0.5, 0.5)  # leave the desktop as found

    print(f"clicked {target} (raw {clicks[0]}); changed fraction in {box}: {fraction:.4f}")
    if fraction >= args.threshold:
        print(f"OK: the desktop responds to the harness ({fraction:.4f} >= {args.threshold})")
        return 0

    # The box said nothing changed.  Before concluding anything about the desktop, ask where the
    # frame did change: on a multi-output COSMIC session the resolved click space is a hypothesis
    # about which output a normalized click belongs to, and it can be wrong while the desktop is
    # working perfectly.
    rows, whole = locate_effect(outputs, (frame_width, frame_height), target, before, after)
    if rows and rows[0][3] >= args.threshold:
        name, out_rect, other_box, best = rows[0]
        print(
            f"DIAGNOSIS: the frame DID change - on {name} (frame rect {out_rect[:2]}..{out_rect[2:]}), "
            f"where this run was not looking.\n"
            f"      changed fraction {best:.4f} in {other_box}; whole-frame fraction {whole:.4f}.\n"
            f"      The click space resolved from the display is {src}, but COSMIC normalized this "
            f"click against {name}: the tray this click reaches is on that output, and every stored "
            f"coordinate for this desktop was measured against the other one.\n"
            f"      The desktop is drivable, so this gate passes. Tray-driven items are the ones at "
            f"risk: re-measure them on this arrangement with scripts/measure_menu_rows.py before "
            f"trusting them. Measured this way on the 26.04 box on 2026-12-25, where the same menu "
            f"opened 1700 px away from the box the run was measuring."
        )
        return 0
    if whole >= args.threshold:
        print(f"DIAGNOSIS: the frame changed by {whole:.4f} all over, but no output's menu box moved "
              f"- the click landed somewhere and opened no menu (wrong coordinate for this release, "
              f"or the panel is drawn where the click cannot reach it).")

    print(
        "FAIL: clicking the open coordinate changed nothing. Most likely the\n"
        "      session is at its lock screen or has no panel drawn - a locked\n"
        "      COSMIC session reports LockedHint=no and has no screensaver query,\n"
        "      so this is the only way to see it. Also possible: input injection\n"
        "      is not reaching the compositor (dotool/dotoold, /dev/uinput, the\n"
        "      input group), or this flavor's open coordinate belongs to another\n"
        "      release, or - on a box with more than one output - the output the\n"
        "      clicks land on has no panel tray drawn while another output does.\n"
        f"      Sessions found: wayland={display or 'none'}, x11={xdisplay or 'none'}.\n"
        f"      Frames: {before} {after}"
    )
    if args.allow_locked:
        print("(continuing anyway: --allow-locked)")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
