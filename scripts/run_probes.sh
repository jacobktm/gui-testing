#!/usr/bin/env bash
# One box, one desktop: run the queued measurements strictly one at a time.
#
# Two GUI drivers clicking the same desktop at once produce measurements that describe neither run, so
# this is a sequence, not a loop over jobs.  Each probe writes its own log in /tmp.
set -uo pipefail
cd ~/gui-testing
export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 \
       DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
       XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=COSMIC
run() {
    echo "=== $1 start $(date -u +%FT%TZ)"
    .venv/bin/python "probes/$1.py" > "/tmp/$1.log" 2>&1
    echo "=== $1 exit=$? $(date -u +%FT%TZ)"
}
run llm_vision_available       # capability gate: do pixels reach the configured model at all
run tiling_maximize_panel
run autohide_order_matters
run about_edit_affordance
run som_affordance_loop        # the SoM + multimodal locator, measured against the real About-page row
echo "=== chain done $(date -u +%FT%TZ)"
