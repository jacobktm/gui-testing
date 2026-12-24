#!/usr/bin/env bash
# Grant the COSMIC session permission to take screenshots, then prove it with a real capture.
#
# Why this exists: a freshly installed COSMIC box has an empty permission store, and the screenshot
# portal refuses to draw anything until that permission is settled.  `xdg-desktop-portal`'s
# `src/screenshot.c` reads table `screenshot`, id `screenshot` for the caller's app id, and when the
# answer is not a yes it asks an on-screen `Access` dialog.  Over ssh nobody is at the screen to
# answer, the dialog call times out, and the core denies the request:
#
#     $ cosmic-screenshot --interactive=false --notify=false
#     Error taking screenshot: Portal request didn't succeed: Other      (after ~30 s)
#     $ journalctl --user -b | grep 'access dialog'
#     xdg-desktop-portal[2789]: Failed to show access dialog: Timeout was reached
#
# Measured on 10.17.90.120 and 10.17.91.235 on 2026-12-24, both reinstalled that morning: every
# capture failed that way until the permission row was written, and the row survives reboot in
# ~/.local/share/flatpak/db/screenshot.  A granted box lands a real frame (4.0 MB PNG on the
# 3840x1200 layout, 4791 distinct colours).
#
# The word to write depends on which portal core is installed, and getting it wrong is invisible:
# 1.18.4's `permissions.c` compares against lowercase `yes`/`no`/`ask`, so a row written as `YES`
# falls through `permissions_to_tristate()` with
#
#     xdg-desktop-portal[2789]: Wrong permission format, ignoring (YES)
#
# and the box goes straight back to timing out on a dialog.  Measured: 24.04 (core 1.18.4-1ubuntu2)
# captures only with `yes`; 26.04 (core 1.21.1+ds) captures with `YES`.  The release where the
# comparison changed is not pinned down, so the version only picks which form to try first and the
# capture decides; if the first form is refused the other one is written and capture tried again.
#
# Which app id the core asks about is also not readable from the box: `get_permissions_sync()` looks
# up the caller's id in the row's map and cosmic-screenshot does not announce what it resolves to, so
# all three plausible keys are written - the executable name, the desktop-file id from
# /usr/share/applications/com.system76.CosmicScreenshot.desktop, and the empty id the core uses for a
# host process whose app id it cannot determine.  Removing any of them was measured to break capture
# again, so none is skipped.
#
#   ssh system76@10.17.90.120 'bash ~/gui-testing/scripts/grant_screenshot_permission.sh'
set -uo pipefail

export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/1000}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
if [ -z "${WAYLAND_DISPLAY:-}" ]; then
    export WAYLAND_DISPLAY=$(ls "$XDG_RUNTIME_DIR" 2>/dev/null | grep -oE 'wayland-[0-9]+' | head -1)
fi
export XDG_SESSION_TYPE=${XDG_SESSION_TYPE:-wayland}
export XDG_CURRENT_DESKTOP=${XDG_CURRENT_DESKTOP:-COSMIC}

STORE=org.freedesktop.impl.portal.PermissionStore
STORE_PATH=/org/freedesktop/impl/portal/PermissionStore

if ! pgrep -x cosmic-comp >/dev/null 2>&1; then
    echo "FAIL: no cosmic-comp running, so there is no session to grant permission in"
    exit 1
fi

core_version=$(dpkg-query -W -f='${Version}' xdg-desktop-portal 2>/dev/null)
core_mm=$(printf '%s' "$core_version" | sed -n 's/^\([0-9]*\.[0-9]*\).*/\1/p')
case "$core_mm" in
    1.1[0-8]*) first=yes; second=YES ;;
    *) first=YES; second=yes ;;
esac
echo "portal core: xdg-desktop-portal ${core_version:-unknown} (parsed $first first)"

write() {
    local value=$1 app
    for app in cosmic-screenshot com.system76.CosmicScreenshot ''; do
        # SetPermission(table, create, id, app, permissions) - version 2 of the store interface.
        busctl --user call "$STORE" "$STORE_PATH" "$STORE" SetPermission \
            sbssas screenshot true screenshot "$app" 1 "$value" >/dev/null 2>&1
    done
    echo "wrote screenshot permission = $value for the three app ids this binary could resolve to"
}

attempt() {
    local save_dir out frame
    save_dir=$(mktemp -d)
    out=$(timeout 60 cosmic-screenshot --interactive=false --notify=false --save-dir "$save_dir" 2>&1)
    frame=$(ls -t "$save_dir"/*.png 2>/dev/null | head -1)
    if [ -n "$frame" ] && [ -s "$frame" ]; then
        echo "capture works with permission '$1': $(basename "$frame") $(stat -c %s "$frame") bytes"
        rm -rf "$save_dir"
        return 0
    fi
    echo "  refused with '$1': ${out:-no output}" >&2
    rm -rf "$save_dir"
    return 1
}

write "$first"
if attempt "$first"; then
    exit 0
fi

write "$second"
if attempt "$second"; then
    exit 0
fi

echo "STILL BLOCKED: neither '$first' nor '$second' let a capture through, so the portal is refusing" >&2
echo "it for another reason.  Look for the reason next to the attempt:" >&2
echo "  journalctl --user -b | grep -iE 'access dialog|permission format|backend call'" >&2
exit 1
