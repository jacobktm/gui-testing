#!/usr/bin/env bash
# Wait for the box's graphical session to be usable, then say so.
#
# Why this exists: a suite launched right after a reboot skips *everything* with "no Wayland compositor
# reachable", because the session - and its wayland-N socket - takes a minute or two to appear after the
# machine answers ssh again.  That happened on 2026-12-23: run 20261223T204305Z on 10.17.90.120 skipped all
# three time-format tests at the capability gate, and the equivalent launch on 10.17.91.235 was wiped by the
# session still coming up, and the only clue was the socket's own timestamp being a minute newer than the run
# id.  A skip that is really "you were too early" wastes a machine's afternoon and reads like a product gap.
#
# So: poll for the socket, then prove the compositor answers, then prove a screenshot works.  Exit 0 only when
# all three hold; the reasons print as they are found.
#
#   ssh system76@10.17.90.120 'bash ~/gui-testing/scripts/wait_for_session.sh'
#   WAIT_SESSION_TIMEOUT=600 ssh ... 'bash ~/gui-testing/scripts/wait_for_session.sh'
set -u
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/1000}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
export XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=COSMIC

TIMEOUT=${WAIT_SESSION_TIMEOUT:-240}
deadline=$(( $(date +%s) + TIMEOUT ))
socket=""

echo "waiting up to ${TIMEOUT}s for a wayland socket in $XDG_RUNTIME_DIR"
while [ "$(date +%s)" -lt "$deadline" ]; do
    for candidate in "$XDG_RUNTIME_DIR"/wayland-*; do
        [ -S "$candidate" ] || continue
        socket=${candidate##*/}
        break
    done
    [ -n "$socket" ] && break
    sleep 5
done
if [ -z "$socket" ]; then
    echo "FAIL: no wayland-N socket appeared in $XDG_RUNTIME_DIR within ${TIMEOUT}s"
    echo "  sessions: $(loginctl list-sessions --no-legend 2>/dev/null | tr '\n' ';')"
    exit 1
fi
export WAYLAND_DISPLAY=$socket
echo "socket: $WAYLAND_DISPLAY (created $(stat -c %y "$XDG_RUNTIME_DIR/$socket" 2>/dev/null))"

if ! pgrep -x cosmic-comp >/dev/null 2>&1; then
    echo "FAIL: no cosmic-comp process, so nothing is drawing the screen"
    exit 1
fi
echo "compositor: cosmic-comp pid $(pgrep -x cosmic-comp | head -1)"

if ! timeout 20 cosmic-randr list 2>/dev/null | grep -q '(enabled)'; then
    echo "FAIL: cosmic-randr reports no enabled output on $WAYLAND_DISPLAY"
    exit 1
fi
# The output names are preceded by SGR escapes (`\x1b[1mHDMI-A-1\x1b[0m (enabled)`), so an anchored
# `^[A-Za-z]+-` grep matches nothing and the line prints empty - which it did on both boxes on
# 2026-12-24, making a healthy two-output session look like it had no outputs at all.
#
# The positions go with the names, because a GUI run's every coordinate assumes the layout the box is
# supposed to have, and a test that drags display tiles can leave it otherwise: found holding
# `HDMI-A-1 (0,0) / eDP-1 (0,1080)`, a vertical stack, after tests that had only ever moved between two
# horizontal layouts.  The next capture read 1920x2280 instead of 3840x1200, and the frames it produced
# were uninterpretable.
arrangement="$(cosmic-randr list 2>/dev/null | sed 's/\x1b\[[0-9;]*m//g' \
    | awk '/^[A-Za-z0-9_.-]+ \(/ {name=$1} /Position:/ {print name"@"$2}' | tr '\n' ' ')"
echo "outputs: ${arrangement:-none}"

# `cosmic-screenshot` takes no output path.  Measured on 2026-12-24 against cosmic-screenshot
# 1.12.0~1797951932: `--help` lists --interactive, --modal, --notify and -s/--save-dir, and
# `--file` (which an earlier revision of this script used) is rejected outright with
# "error: unexpected argument '--file' found" - so that revision failed its own gate on every box.
# The framework's own backend already asks the tool the same way (harness/screenshots/screenshot.py:
# --interactive=false --notify=false, landing in ~/Pictures), so the gate does too, in a directory
# it created for the purpose.
shot_dir=$(mktemp -d)
shot_out=$(timeout 60 cosmic-screenshot --interactive=false --notify=false --save-dir "$shot_dir" 2>&1)
shot=$(ls -t "$shot_dir"/*.png 2>/dev/null | head -1)
if [ ! -s "$shot" ]; then
    echo "FAIL: cosmic-screenshot produced no file on $WAYLAND_DISPLAY: ${shot_out:-no output}"
    echo "  a fresh COSMIC box also needs the screenshot permission: bash"
    echo "  scripts/grant_screenshot_permission.sh (the portal refuses capture until it is granted)"
    rm -rf "$shot_dir"
    exit 1
fi
echo "screenshot: $(basename "$shot") $(stat -c %s "$shot") bytes"
rm -rf "$shot_dir"
echo "READY: session usable - export WAYLAND_DISPLAY=$WAYLAND_DISPLAY when launching"
