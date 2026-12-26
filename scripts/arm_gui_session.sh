#!/usr/bin/env bash
# Bring a lab box back to a GUI-testable state after a run that cleaned up after itself.
#
# Measured 2026-12-25 at the end of the system76-power CLI suite on 10.17.91.235: a finished `pytest.sh`
# run restores autologin and removes the sudoers rule (its own cleanup trap), and its teardown calls
# `restore_idle()` - so COSMIC's screen-off and idle-suspend timers come back.  On the next boot the box
# lands at a greeter with no session, and an idle session suspends before anything can drive it: no GUI
# test can run on it until it is re-armed.  A **lab** box's resting state should be test-ready, so this
# script makes that state the persistent one:
#
#   1. ./pytest.sh --setup-only   re-installs the sudoers rule, re-enables autologin and linger, and sets
#                                 keep-setup ON, so a reboot with no run in flight does not tear any of
#                                 this down again (the boot-time recovery unit otherwise reads "no live
#                                 run at boot" as "this run is over" - the 2026-12-11 lesson, in
#                                 pytest.sh's own comments).
#   2. disable_idle(), no save    sets screen_off_time, suspend_on_ac_time and suspend_on_battery_time to
#                                 None.  Deliberately WITHOUT saving the originals: an idle_state.json
#                                 would let a later suite restore the timers and put the box back into the
#                                 state this script exists to undo.  With no state file, the next run's
#                                 first-wins save captures the None values as the "originals", and its
#                                 teardown then restores None - the test-ready box feeds itself.
#   3. reboot-graceful            cosmic-idle reads its config at session start, so the clean logged-in
#                                 session with never-off display and no idle suspend is the one the boot
#                                 brings up (autologin + keep-setup from step 1 are what make that boot
#                                 come back to a session instead of a greeter).
#
# Sudo: the sudoers grant may be gone (step 0 is exactly the state a finished run leaves), so step 1 takes
# the documented `GUI_TESTING_SUDO_STDIN=1` path and expects the passphrase on **stdin** - an already
# armed box never reads it (`sudo -n true` answers first).  After step 1 the NOPASSWD grant is back, and
# the reboot needs no password at all.  Drive it over a plain `ssh` (no `-t`): the passphrase is read from
# stdin, and a remote tty echoes it back into the calling transcript.
#
# Usage, on the box:
#   printf '%s\n' <sudo-passphrase> | bash scripts/arm_gui_session.sh
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
PRIV_BIN=/usr/local/libexec/gui-testing-privileged

# Do not fight a live run: its setup and teardown are exactly what this script re-does, and racing the
# teardown means both sides write autologin and the idle keys at the same moment.  Print what was found:
# on 2026-12-25 this refusal cost a chain because nothing said *which* process it meant, and the only way
# to find out was to go looking - where the answer turned out to be a harness unit-test run, which is a
# run (it stamps the marker and arms the same protection) and is easy to forget precisely because it never
# touches the desktop.  Defunct processes are not runs: a zombie has exited, is waiting to be reaped, and
# keeps its /proc entry and command line, so an hour-old replay that had already written its report kept
# refusing the arming of 10.17.90.120 until it was cleared by hand.
LIVE="$(pgrep -f '[p]ytest.sh|[p]ytest' | while read -r pid; do
            state="$(ps -o stat= -p "$pid" 2>/dev/null | tr -d '[:space:]')"
            case "$state" in
                ''|Z*) ;;
                *) ps -o pid=,stat=,args= -p "$pid" 2>/dev/null ;;
            esac
        done | head -3)"
if [[ -n "$LIVE" ]]; then
    echo "Refusing: a pytest run is live on this machine; run this after it finishes." >&2
    echo "  processes found:" >&2
    while IFS= read -r line; do
        echo "    $line" >&2
    done <<< "$LIVE"
    echo "  (defunct processes are not counted; if these are not your run, look at" >&2
    echo "   ~/.local/share/gui-testing/run-active and ./pytest.sh --cleanup)" >&2
    exit 1
fi

echo "== step 1: sudoers rule, autologin, linger, keep-setup =="
if ! GUI_TESTING_SUDO_STDIN=1 ./pytest.sh --setup-only; then
    echo "not armed: --setup-only failed." >&2
    # Named at the point of failure rather than only in this script's header, because it is the failure mode
    # that recurs: measured twice on 2026-12-26 (10.17.90.120 and 10.17.91.235), an arm invoked without the
    # passphrase on stdin fails here, and everything downstream then misreads.  The box stays at
    # `cosmic-greeter`, `cosmic-randr` answers `Error: WaylandConnection(NoCompositor)`, `pytest.sh` refuses to
    # run, and an operator watching only the later steps concludes the desktop is broken.
    echo "  This step reads the sudo passphrase from stdin.  Drive it as:" >&2
    echo "    printf '%s\\n' <sudo-passphrase> | ssh <box> 'bash scripts/arm_gui_session.sh'" >&2
    echo "  (a plain ssh, never -t: a remote tty echoes the passphrase back into the transcript)." >&2
    echo "  If it still fails, the passphrase is not the problem: run './pytest.sh --setup-only' by hand" >&2
    echo "  on the box and read what it says." >&2
    exit 1
fi

echo ""
echo "== step 2: idle/suspend/screen-off set to None, originals NOT kept =="
rm -f ~/.local/share/gui-testing/idle_state.json
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/1000}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/1000/bus}"
export XDG_CURRENT_DESKTOP="${XDG_CURRENT_DESKTOP:-COSMIC}"
.venv/bin/python -c 'import json; from harness.reboot.idle import disable_idle; print(json.dumps(disable_idle(), sort_keys=True))' \
    || echo "Warning: disable_idle reported a failure; check the desktop detection above." >&2
echo "idle config on disk now:"
for key in screen_off_time suspend_on_ac_time suspend_on_battery_time; do
    file=~/.config/cosmic/com.system76.CosmicIdle/v1/$key
    printf '  %s=%s\n' "$key" "$([ -e "$file" ] && tr -d '\n' < "$file" || echo MISSING)"
done

echo ""
echo "== step 3: reboot into the clean session =="
if ! sudo -n "$PRIV_BIN" reboot-graceful; then
    echo "reboot failed - the sudoers grant should be back from step 1; check 'sudo -n $PRIV_BIN status'." >&2
    exit 1
fi
echo "rebooting; autologin + keep-setup bring the session back, and the box is GUI-ready when it does."
