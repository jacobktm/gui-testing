#!/usr/bin/env bash
# Launch the probe chain and then the cosmic-settings suite on a lab box, in the background, so the
# desktop is only ever driven by one process at a time and the ssh session can close.
set -uo pipefail
box="${1:?usage: launch_suite.sh system76@host}"
ssh -o ConnectTimeout=25 -o ConnectionAttempts=3 "$box" 'cd ~/gui-testing && chmod +x scripts/run_probes.sh && nohup bash -c "bash scripts/run_probes.sh; export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=COSMIC RUN_DESTRUCTIVE_TESTS=1; .venv/bin/python -m pytest tests/cosmic-settings -q -rs --durations=8 > /tmp/suite.log 2>&1" > /tmp/chain.log 2>&1 & echo launched'
