#!/usr/bin/env bash
# Launch the probe chain and then the cosmic-settings suite on a lab box, in the background, so the
# desktop is only ever driven by one process at a time and the ssh session can close.
#
# It waits for the session first, and derives WAYLAND_DISPLAY from the socket instead of naming it:
# a suite started while the graphical session is still coming up skips every test at the capability
# gate ("no Wayland compositor reachable"), which is what happened on 2026-12-23 after an upgrade and
# reboot - run 20261223T204305Z on 10.17.90.120 produced three skips and no measurement at all.
set -uo pipefail
box="${1:?usage: launch_suite.sh system76@host}"
ssh -o ConnectTimeout=25 -o ConnectionAttempts=3 "$box" 'cd ~/gui-testing && chmod +x scripts/*.sh \
  && bash scripts/wait_for_session.sh || { echo "not launching: the session is not usable"; exit 1; }
display=$(ls /run/user/1000 | grep -oE "wayland-[0-9]+" | head -1)
echo "launching against $display"
nohup bash -c "bash scripts/run_probes.sh; export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=$display DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=COSMIC RUN_DESTRUCTIVE_TESTS=1; .venv/bin/python -m pytest tests/cosmic-settings -q -rs --durations=8 > /tmp/suite.log 2>&1" > /tmp/chain.log 2>&1 &
echo launched'
