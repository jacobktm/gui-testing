#!/usr/bin/env bash
# One-use box-side watcher: when the live test run finishes, immediately put the box back into the
# GUI-ready resting state.
#
# Why it races: a finished `pytest.sh` run restores autologin and re-enables COSMIC's idle-suspend timer
# (its teardown does exactly that, on purpose - see arm_gui_session.sh for the whole story), and a
# suspended lab box cannot be ssh'd into at all.  The window between the run's last moment and the
# session suspending is the only one there is, so this watcher lives ON the box and polls every few
# seconds rather than being driven over ssh from a workstation.
#
# It waits for the run by watching for the marker file the `pytest.sh` setup writes (the run marker),
# not by pgrep: a pgrep of "pytest" would match the watcher's own command line and then wait forever,
# which is a way to miss a race you are running.
#
# Usage, on the box:  nohup bash scripts/watch_and_arm_gui.sh > ~/logs/arm-gui.log 2>&1 < /dev/null &
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

# The marker `harness/reboot/recovery.py` maintains while a run is in progress
# (RUN_ACTIVE_NAME there); the run's cleanup calls clear_run_active(), which is the
# exact moment the box flips back to "suspendable".
MARKER="${GUI_TESTING_MARKER:-$HOME/.local/share/gui-testing/run-active}"
found=$(ls -1 "$HOME/.local/share/gui-testing" 2>/dev/null | tr '\n' ' ')
echo "gui-testing state dir holds: ${found:-empty}; watching $MARKER"

while [[ -e "$MARKER" ]]; do sleep 3; done
# The marker vanishes with the run's cleanup; a beat later the idle timers are live again.
sleep 2
echo "run over at $(date -Is); arming now"
printf '%s\n' "${SUDO_PASSPHRASE:-system76}" | bash scripts/arm_gui_session.sh
rc=$?
echo "arm_gui_session rc=$rc"
exit $rc
