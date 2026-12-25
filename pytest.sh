#!/usr/bin/env bash
# pytest.sh — Activate the venv and run pytest.
#
# Usage:
#   ./pytest.sh                                    # run all tests (verbose)
#   ./pytest.sh system76-power                     # resolves to tests/system76-power/
#   ./pytest.sh system76-power/test_cli_full.py    # resolves to tests/system76-power/test_cli_full.py
#   ./pytest.sh tests/harness                      # run a directory
#   ./pytest.sh -k "reboot"                        # pass any pytest args
#   ./pytest.sh --clean                            # remove old artifact runs, then run
#   ./pytest.sh --clean-only                        # remove old artifact runs and exit
#   ./pytest.sh --cleanup                           # undo machine state left by an aborted run, then exit
#   ./pytest.sh --setup-only                        # arm sudo/autologin/linger, then exit (no tests)
#
# Environment variables:
#   RUN_DESTRUCTIVE_TESTS=1   enable destructive/reboot tests
#   GUI_TESTING_ARTIFACTS     override artifacts root directory
#   GUI_TESTING_SUDO_STDIN=1  arm with no terminal: read the sudo passphrase from stdin once, in this process.
#                             For a first `--setup-only` on a machine that has never been armed.  Needed because
#                             sudo-rs (Pop!_OS 26.04) keys its cached credential to the authenticating process,
#                             so priming in the shell you ssh into does not carry into this script.  Nothing is
#                             stored and nothing is echoed; a box already armed takes the `sudo -n` path and
#                             never reads stdin.  Example:
#                               printf '%s\\n' "$PASS" | ssh box 'cd gui-testing && GUI_TESTING_SUDO_STDIN=1 ./pytest.sh --setup-only'
#                             Do **not** add `-t` to that ssh.  This script reads stdin itself, so it needs no
#                             terminal, and with a remote tty allocated the tty echoes the passphrase straight
#                             back into whatever captured the session - done exactly that on 2026-12-25 and
#                             read the box's password back in the local transcript.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Root-owned helper and the sudoers rule that whitelists it.  Defined here
# because --cleanup needs both before the privileged-setup section runs (a
# crashed run is exactly the case where the rule is still installed).
SUDOERS_FILE="/etc/sudoers.d/gui-testing"
PRIV_BIN="/usr/local/libexec/gui-testing-privileged"
PRIV_SNAPSHOT="/usr/local/libexec/gui-testing"

# Run destructive/reboot tests by default (this harness is for system testing)
export RUN_DESTRUCTIVE_TESTS="${RUN_DESTRUCTIVE_TESTS:-1}"

VENV_DIR="$SCRIPT_DIR/.venv"
if [[ ! -f "$VENV_DIR/bin/activate" ]]; then
    echo "Error: virtual environment not found at $VENV_DIR" >&2
    echo "Run setup.sh first." >&2
    exit 1
fi

# --- Parse flags ---
CLEAN=false
CLEAN_ONLY=false
MACHINE_CLEANUP=false
SETUP_ONLY=false
PYTEST_ARGS=()

for arg in "$@"; do
    case "$arg" in
        --clean)
            CLEAN=true
            ;;
        --clean-only)
            CLEAN=true
            CLEAN_ONLY=true
            ;;
        --cleanup)
            MACHINE_CLEANUP=true
            ;;
        --setup-only)
            SETUP_ONLY=true
            ;;
        *)
            # Resolve shorthand: if arg doesn't exist as a path but
            # tests/<arg> does, use that.
            if [[ ! -e "$arg" && -e "tests/$arg" ]]; then
                PYTEST_ARGS+=("tests/$arg")
            else
                PYTEST_ARGS+=("$arg")
            fi
            ;;
    esac
done

# --- Cleanup old artifact runs ---
if $CLEAN; then
    ARTIFACTS_ROOT="${GUI_TESTING_ARTIFACTS:-$SCRIPT_DIR/artifacts}"
    if [[ -d "$ARTIFACTS_ROOT" ]]; then
        mapfile -t RUNS < <(ls -1dt "$ARTIFACTS_ROOT"/20* 2>/dev/null || true)
        if [[ ${#RUNS[@]} -gt 5 ]]; then
            echo "Cleaning old artifact runs (keeping 5 most recent)..."
            for run in "${RUNS[@]:5}"; do
                rm -rf "$run"
                echo "  removed $(basename "$run")"
            done
        else
            echo "No old artifact runs to clean (found ${#RUNS[@]})."
        fi
    fi
fi

# --- Undo machine state left behind by an aborted run ---
# A reboot kills pytest on purpose, and a hard freeze or power cut can kill the
# resume path with it.  What survives is state a run leaves invisibly and that
# --clean does not touch: the passwordless sudoers rule, autologin in the
# display-manager config, resume units, this user's idle/screen-lock policy, and
# the run marker.  --cleanup reverses all of it and never runs tests.
if $MACHINE_CLEANUP; then
    echo "Undoing machine state left by a test run..."

    # Root side: sudoers rule, resume units, autologin config.  The helper is
    # the whitelisted command while the rule is still installed (which is the
    # case being cleaned up); if the rule is already gone, fall back to
    # interactive sudo, and if the helper is missing, restore from this
    # checkout as root.
    if [[ -x "$PRIV_BIN" ]]; then
        # Clear "leave the setup alone" first: it is set by --setup-only and by
        # hand while debugging, and it makes the recovery path below do nothing.
        sudo -n "$PRIV_BIN" keep-setup off >/dev/null 2>&1 || true
        # Do not hide which half failed.  The previous form sent the helper's own
        # output to /dev/null and fell back to an interactive sudo, which cannot
        # prompt over ssh: the operator saw "a terminal is required to read the
        # password" and could not tell a sudo problem from a helper problem (seen on
        # the COSMIC box, 2026-12-14, where the helper itself was the thing that
        # failed and the grant was already gone).
        if sudo -n "$PRIV_BIN" recover; then
            :
        elif sudo "$PRIV_BIN" recover; then
            echo "  (the helper needed a password and answered)"
        else
            echo "Warning: neither passwordless sudo nor interactive sudo could run the helper." >&2
            echo "         Repair from a terminal where sudo works:" >&2
            echo "           sudo $PRIV_BIN recover" >&2
        fi
    else
        echo "  no helper installed at $PRIV_BIN; restoring from this checkout"
        sudo python3 -B -s -m harness.reboot recover \
            || echo "Warning: could not restore autologin/sudoers; they may need manual repair." >&2
    fi

    # User side, which root cannot reach: idle/screen-lock policy is per-user
    # desktop state, and so is the run marker that keeps recovery quiet.
    if [[ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ]]; then
        echo "  note: no desktop session bus in this environment; GNOME/COSMIC"
        echo "        idle/lock policy may not be reachable from here"
    fi
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from harness.reboot.idle import restore_idle; from harness.reboot.recovery import clear_run_active; print("idle/lock policy restored:", restore_idle()); print("run marker removed:", clear_run_active())' "$SCRIPT_DIR" \
        || echo "Warning: idle/lock restore failed; run ./pytest.sh --cleanup from the desktop session." >&2

    # Say what is left, so a half-cleaned machine cannot pass for a clean one.
    # These are read-only checks that need no privilege: the helper's own `status`
    # asks for the grant this path has just removed, so on a correctly cleaned box
    # it always failed and the old line printed only the unit's name, which told
    # nobody whether the backstop was still enabled.
    echo "  remaining state:"
    if [[ -e "$SUDOERS_FILE" ]]; then
        echo "    passwordless sudo grant: STILL PRESENT ($SUDOERS_FILE)"
    else
        echo "    passwordless sudo grant: absent"
    fi
    unit_state="$(systemctl is-enabled gui-testing-recover.service 2>&1 | head -1)"
    if [[ "$unit_state" == "enabled" ]]; then
        echo "    boot-time recovery unit: ENABLED - harness state is still on this machine"
    else
        echo "    boot-time recovery unit: $unit_state"
    fi
    resume_state="$(systemctl --user is-enabled gui-testing-resume.service 2>&1 | head -1)"
    echo "    resume unit (this user): $resume_state"
    echo "Machine cleanup complete. Artifacts were left alone (see --clean-only)."
    exit 0
fi

if $CLEAN_ONLY; then
    echo "Cleanup complete."
    exit 0
fi

# --- Tree preflight: imports must resolve before anything is armed ---
# A conftest that imports a name its package does not re-export passes py_compile,
# passes an AST pass over itself, and fails when pytest loads conftest.py.  Seen
# on 2026-12-11 on a freshly prepared machine: the run died in conftest import
# after the box had been armed for reboot-aware testing and before one piece of
# evidence existed.  Checking here costs a parse and has nothing to undo.
IMPORT_LOG="${TMPDIR:-/tmp}/gui-testing-imports.log"
if [[ -f "$SCRIPT_DIR/scripts/check_imports.py" ]]; then
    if ! python3 "$SCRIPT_DIR/scripts/check_imports.py" "$SCRIPT_DIR" > "$IMPORT_LOG" 2>&1; then
        echo "Refusing to start: this checkout's imports do not resolve." >&2
        sed 's/^/  /' "$IMPORT_LOG" >&2
        echo "  Full output: $IMPORT_LOG" >&2
        exit 1
    fi
fi

# --- Tree preflight: shell must parse too ---
# The code digest covers `.sh` files for a reason: a rewritten `scripts/grant_screenshot_permission.sh` once
# passed a `*.py`-only digest with "code matches" printed (measured 2026-12-24).  The same reasoning applies to
# starting a run with one: `bash -n` is a parse, not an execution, and unlike the attribute checker there is no
# legal-program shape it can misread, so this one may be fatal.
SHELL_SYNTAX=0
while IFS= read -r -d '' script; do
    if ! bash -n "$script" 2>"${TMPDIR:-/tmp}/gui-testing-bash-n.log"; then
        echo "  $script: $(head -1 "${TMPDIR:-/tmp}/gui-testing-bash-n.log")" >&2
        SHELL_SYNTAX=1
    fi
done < <(find "$SCRIPT_DIR/scripts" -name '*.sh' -print0; printf '%s\0' "$SCRIPT_DIR/setup.sh" "$SCRIPT_DIR/pytest.sh")
if [[ "$SHELL_SYNTAX" -ne 0 ]]; then
    echo "Refusing to start: this checkout has a shell script that does not parse." >&2
    exit 1
fi

# --- Suite requirements: a missing witness tool stops the run, it does not skew it ---
# Every suite's witnesses are part of that suite: the Sound items assert on `wpctl get-volume`, the
# time items on `timedatectl`, the Displays items on `cosmic-randr`, and every text-targeted item on
# the English OCR pack.  Missing, each one reads as an empty answer - measured twice, once as "the
# settings page has no words on it" (no tesseract-ocr-eng) and once as "the volume did not change"
# (no wpctl).  Both looked like product bugs and were found hours into a run.  Checking here costs a
# dpkg query and turns them into "this box is incomplete" before any evidence is written.
REQ_LOG="${TMPDIR:-/tmp}/gui-testing-requirements.json"
if [[ -f "$SCRIPT_DIR/scripts/check_setup.py" ]]; then
    # `|| true` is load-bearing.  check_setup.py exits 1 when anything required is absent, and under
    # `set -e` that used to kill pytest.sh with **no output at all** - measured on 2026-12-24, running
    # `pytest.sh --setup-only` over an ssh session that had no WAYLAND_DISPLAY, which is precisely the
    # case the "not fatal" WARNING branch below was written for.  The report is still read; only the
    # exit status is ignored.
    # The venv interpreter, not `python3`: this probe asks whether modules are **importable**, and the modules
    # belong to the environment a run actually uses.  Measured on a freshly built 26.04 box: `.venv/bin/python3`
    # imports `cv2` 5.1.0 and `numpy` 2.5.5, while the system `/usr/bin/python3` has neither - so the preflight
    # reported "opencv: python module cv2 not importable in /usr/bin/python3", `pytest.sh` refused to start, and
    # `--setup-only` never reached the privileged section that installs the reboot helper and its sudoers rule.
    # One wrong interpreter was the whole reason fresh boxes could not be armed.
    "$VENV_DIR/bin/python3" "$SCRIPT_DIR/scripts/check_setup.py" --suite system76-power \
        --suite cosmic-settings --json > "$REQ_LOG" 2>&1 || true
    BLOCKING=$(jq -r '[.missing[] | select(.kind == "tool" or .kind == "config")] | length' \
        "$REQ_LOG" 2>/dev/null || echo 0)
    WARNINGS=$(jq -r '[.missing[] | select(.kind == "session")] | length' "$REQ_LOG" 2>/dev/null \
        || echo 0)
    if [[ "${BLOCKING:-0}" -gt 0 ]]; then
        echo "Refusing to start: this box is missing tools the collected suites assert on." >&2
        jq -r '.missing[] | select(.kind == "tool" or .kind == "config")
               | "  \(.name): \(.problems | join("; "))\n    why: \(.why)\n    install: \(.install | join(" "))"' \
            "$REQ_LOG" >&2 2>/dev/null
        echo "  Fix with: ./setup.sh --update   (or scripts/check_setup.py --install --suite <suite>)" >&2
        echo "  Full report: $REQ_LOG" >&2
        exit 1
    fi
    if [[ "${WARNINGS:-0}" -gt 0 ]]; then
        # Not fatal: conftest locates WAYLAND_DISPLAY/XDG_RUNTIME_DIR itself when the socket exists,
        # which is the normal case for a run started over ssh.
        echo "WARNING: the desktop session is not fully described by the environment; geometry," >&2
        echo "         capture and input may resolve the wrong panel. See $REQ_LOG" >&2
    fi
fi

# --- Names a file reads but never binds ---------------------------------------------------------
# A py_compile pass proves the text parses, and nothing more.  Two NameErrors reached a lab box on
# 2026-12-24 after minutes of GUI work had been spent reaching the line: a witness call on the failure
# path of a passing test, and the wheel primitive the scroll verb had just started using.  Printed, not
# fatal: a name installed at runtime is legal Python, and a preflight must not be able to stop a
# measurement run on a false positive.
if [[ -f "$SCRIPT_DIR/scripts/check_names.py" ]]; then
    NAMES_LOG="${TMPDIR:-/tmp}/gui-testing-names.log"
    python3 "$SCRIPT_DIR/scripts/check_names.py" "$SCRIPT_DIR/harness" "$SCRIPT_DIR/workflows" \
        "$SCRIPT_DIR/tests" "$SCRIPT_DIR/probes" "$SCRIPT_DIR/scripts" "$SCRIPT_DIR/conftest.py" \
        > "$NAMES_LOG" 2>&1 || true
    if grep -q "never bound" "$NAMES_LOG"; then
        echo "WARNING: names read without being bound (a NameError waiting on an unexercised path):" >&2
        grep "never bound" "$NAMES_LOG" | sed 's/^/  /' >&2
    fi
fi

# The same class of defect one level deeper: an attribute that the object's class does not define.  Three
# reached lab boxes on 2026-12-24 (`artifacts.record_test`, `artifacts.directory`, `word.confidence`), each
# after minutes of GUI work had been spent reaching the line.  Also printed, also not fatal.
if [[ -f "$SCRIPT_DIR/scripts/check_attrs.py" ]]; then
    ATTRS_LOG="${TMPDIR:-/tmp}/gui-testing-attrs.log"
    python3 "$SCRIPT_DIR/scripts/check_attrs.py" "$SCRIPT_DIR/harness" "$SCRIPT_DIR/workflows" \
        "$SCRIPT_DIR/tests" "$SCRIPT_DIR/probes" "$SCRIPT_DIR/conftest.py" \
        > "$ATTRS_LOG" 2>&1 || true
    if grep -q "defines no" "$ATTRS_LOG"; then
        echo "WARNING: attributes read off classes that do not define them (an AttributeError waiting):" >&2
        grep "defines no" "$ATTRS_LOG" | sed 's/^/  /' >&2
    fi
fi

# --- Pre-grant screenshot permission on COSMIC (avoids dialog during tests) ---
if command -v cosmic-screenshot >/dev/null 2>&1; then
    busctl --user call org.freedesktop.impl.portal.PermissionStore \
        /org/freedesktop/impl/portal/PermissionStore \
        org.freedesktop.impl.portal.PermissionStore SetPermission \
        sbssas "screenshot" false "com.system76.CosmicScreenshot" "screenshot" 1 "granted" \
        >/dev/null 2>&1 || true

    # Trigger a test screenshot to surface the permission dialog early.
    # The user can dismiss it during setup so tests don't block on it.
    #
    # This goes through the harness's own capture path rather than a hand-rolled
    # one, because the hand-rolled version used to report success on no evidence:
    # it looked for any file matching ~/Pictures/Screenshot_*.png - a GNOME name
    # pattern, and any leftover file qualified - and printed "Screenshot OK" even
    # when the move that was supposed to prove it had failed (`mv ... || true`),
    # into a directory that did not exist on the machine (/tmp/opencode on the
    # COSMIC box of 2026-12-11).  `capture()` is what a run actually uses: it
    # snapshots the landing directory first, waits for a file that appeared *after*
    # the trigger, and reads back the dimensions.
    echo ""
    echo "Taking a test screenshot to verify permission (dismiss any dialog that appears)..."
    TEST_SHOT="${TMPDIR:-/tmp}/gui-testing-preflight-shot.png"
    rm -f "$TEST_SHOT"
    if "$VENV_DIR/bin/python3" -c 'import sys
sys.path.insert(0, sys.argv[1])
from harness.screenshots.screenshot import capture
try:
    shot = capture(sys.argv[2])
    print(f"  {shot.tool}: {shot.width}x{shot.height} -> {shot.path}")
except Exception as exc:
    print(f"  capture failed: {exc}")
    raise SystemExit(1)' "$SCRIPT_DIR" "$TEST_SHOT"; then
        echo "Screenshot OK: $TEST_SHOT"
    else
        echo "Warning: no screenshot was captured." >&2
        echo "         A permission dialog may need dismissing, or there is no graphical" >&2
        echo "         session in this environment; GUI checks cannot run without capture." >&2
    fi
    echo ""
fi

# --- GUI preflight: can this session actually be driven? ---
# A locked COSMIC session is invisible to every query the desktop offers:
# --- One driver per desktop ---
# A second harness driving the same pointer corrupts the first run's verdicts in a way
# nothing can see afterwards: on 2026-12-25 a manual `measure_menu_rows.py` sweep ran
# against a box that was mid-suite, and the suite finished with a normal-looking verdict
# table while its profile readbacks were answering the sweep's clicks.  The run marker is
# how a live run says it is busy, and only a marker stamped with this boot id and
# refreshed recently counts, so a crash or a reboot never blocks the next run.
# GUI_TESTING_ALLOW_CONCURRENT=1 overrides, for an operator who knows that run is dead.
if ! $CLEAN_ONLY && ! $SETUP_ONLY && [[ "${GUI_TESTING_ALLOW_CONCURRENT:-0}" != "1" ]]; then
    LIVE_RUN="$([[ -x "$VENV_DIR/bin/python3" ]] && PYTHONPATH="$SCRIPT_DIR" "$VENV_DIR/bin/python3" -c 'from harness.reboot.recovery import suite_is_running; marker = suite_is_running(); print(marker.get("run_dir", "") if marker else "")' 2>/dev/null || true)"
    if [[ -n "$LIVE_RUN" ]]; then
        echo "" >&2
        echo "Refusing to start: a test run is already in progress on this machine:" >&2
        echo "  $LIVE_RUN" >&2
        echo "  Two drivers on one desktop make both runs meaningless - each one's witnesses" >&2
        echo "  answer the other's clicks, and the report cannot show it.  Wait for the run to" >&2
        echo "  finish, or set GUI_TESTING_ALLOW_CONCURRENT=1 if you are sure it is dead." >&2
        exit 1
    fi
fi

# `loginctl` says LockedHint=no even for a session locked by `loginctl
# lock-session`, cosmic-idle implements only Inhibit/UnInhibit on
# org.freedesktop.ScreenSaver (no GetActive), and a capture of the lock screen
# simply has no panel in it.  Started against one, a run fails every GUI item for
# a reason no report mentions.  One click on the flavor's open coordinate,
# measured by whether the region below it changed, answers the question in two
# seconds - and it also catches dead input injection and a missing Wayland
# socket.  Set GUI_TESTING_SKIP_GUI_PREFLIGHT=1 to start regardless.
if [[ "${GUI_TESTING_SKIP_GUI_PREFLIGHT:-0}" != "1" ]] && ! $CLEAN_ONLY && ! $SETUP_ONLY; then
    echo ""
    echo "GUI preflight: clicking the desktop's open coordinate and looking for a menu..."
    PREFLIGHT_FLAGS=()
    if [[ "${GUI_TESTING_ALLOW_CONCURRENT:-0}" == "1" ]]; then
        PREFLIGHT_FLAGS+=(--allow-concurrent)
    fi
    if ! "$VENV_DIR/bin/python3" "$SCRIPT_DIR/scripts/gui_preflight.py" "${PREFLIGHT_FLAGS[@]}"; then
        echo "" >&2
        echo "Refusing to start: the desktop did not respond to the harness." >&2
        echo "  Unlock the session (or fix injection), then start again; or set" >&2
        echo "  GUI_TESTING_SKIP_GUI_PREFLIGHT=1 to run anyway." >&2
        exit 1
    fi
    echo ""
elif $SETUP_ONLY && [[ "${GUI_TESTING_SKIP_GUI_PREFLIGHT:-0}" != "1" ]]; then
    # Arming does not need a desktop it can click on, and the machine usually has
    # no user session at this point - right after --cleanup, or after a crashed run
    # that left it at the greeter.  Gating setup on the desktop used to abort
    # --setup-only before the privileged section ran, and say "the arming is left
    # in place" about a machine nothing had armed (observed on the COSMIC box,
    # 2026-12-14: autologin still 0 lines, grant absent, after two --setup-only
    # runs that each exited 0).  A run still cannot start against a dead desktop.
    echo ""
    echo "Skipping the GUI preflight: --setup-only arms the machine, and a machine"
    echo "being armed usually has no user session to click on yet."
fi

# --- Determine if reboot test setup is needed ---
NEEDS_REBOOT_SETUP=false
if [[ "${RUN_DESTRUCTIVE_TESTS:-}" == "1" ]] || $SETUP_ONLY; then
    # Reboot setup is needed for brightness reboot test and any graphics
    # transition tests. Enable whenever destructive tests run - and always for
    # --setup-only, which exists precisely to do this half on its own.
    NEEDS_REBOOT_SETUP=true
fi

# --- Privileged setup: one narrow sudoers grant plus a root-owned helper ---
# The old rule granted "python3 -m harness.reboot <subcmd>" plus tee/cat/rm on
# assorted paths.  That is a root escalation: sudo keeps the caller's working
# directory and python puts it on sys.path, so any local process could run
# arbitrary code as root from a hostile CWD.  The rule below grants a single
# fixed, root-owned script instead, and that script decides what may happen.
CREATED_SUDOERS=false
export GUI_TESTING_PRIVILEGED_HELPER="$PRIV_BIN"
export GUI_TESTING_PRIVILEGED_SNAPSHOT="$PRIV_SNAPSHOT"

run_as_root() {
    # Root, prompt if it has to.  A first run started from a terminal is the
    # normal case and sudo asks there.  A run that is only *reusing* a grant
    # somebody else armed (started over ssh, from a timer) has no terminal to
    # ask on, so prefer the already-valid credential when there is one: without
    # this, sudo stops with "a terminal is required to read the password" and
    # the caller cannot tell that apart from a denial.
    if sudo -n true 2>/dev/null; then
        sudo -n "$@"
    elif [[ "${GUI_TESTING_SUDO_STDIN:-0}" == "1" ]] && prime_root_from_stdin; then
        sudo -n "$@"
    else
        sudo "$@"
    fi
}

SUDO_PRIMED=false
prime_root_from_stdin() {
    # `GUI_TESTING_SUDO_STDIN=1`: arm this machine from a pipe, with no terminal anywhere.  Measured on the
    # fresh 26.04 box (sudo-rs 0.2.13, 2026-12-25): sudo's cached credential is keyed to the **process** that
    # authenticated, so priming in the calling shell does nothing for `pytest.sh`, which authenticates as a
    # different process - `sudo -n true` succeeded in the shell and failed inside this script, and the run died
    # with "sudo: A terminal is required to authenticate" before it could install the helper.  So the password
    # is read here, once, by the process that will use it, and every later `sudo -n` in this process reuses it.
    #
    # The flag is deliberate: stdin of this script is usually somebody's here-doc of commands, and reading a
    # "password" from that would feed a command line to sudo.  Nothing is stored, nothing is echoed, and a box
    # that has already been armed never takes this path, because `sudo -n true` answers first.
    if $SUDO_PRIMED; then
        return 0
    fi
    local passphrase
    if ! IFS= read -r -s passphrase; then
        echo "  GUI_TESTING_SUDO_STDIN=1 was set but stdin held nothing to read." >&2
        return 1
    fi
    if ! printf '%s\n' "$passphrase" | sudo -S -p '' true 2>/dev/null; then
        echo "  the passphrase read from stdin was refused by sudo." >&2
        return 1
    fi
    passphrase=""
    SUDO_PRIMED=true
    echo "  authenticated once for this run, from stdin, as asked."
    return 0
}

install_privileged_helper() {
    # Copy the code that will run as root into a root-owned location outside the
    # repository, then install the wrapper that executes it.  Refreshed every
    # run, so it always matches the checkout that asked for it.
    #
    # Staged, never overwritten in place: the installed wrapper runs *this*
    # directory, so a refresh that fails halfway used to leave the machine with
    # no helper at all - the old order deleted $PRIV_SNAPSHOT/harness before
    # copying the new one, and a denied or failed copy after that deletion took
    # out reboots, autologin and recovery for every later run.  Now the new code
    # is assembled beside the old, swapped in by rename, and renamed back if the
    # swap fails.
    run_as_root install -d -m 0755 -o root -g root "$PRIV_SNAPSHOT" || return 1
    local stage="${PRIV_SNAPSHOT}.staging"
    local previous="${PRIV_SNAPSHOT}/harness.previous"
    run_as_root rm -rf "$stage"
    if ! run_as_root cp -a "$SCRIPT_DIR/harness" "$stage"; then
        run_as_root rm -rf "$stage"
        return 1
    fi
    run_as_root find "$stage" -name '__pycache__' -type d -exec rm -rf '{}' + 2>/dev/null
    run_as_root chown -R root:root "$stage" || { run_as_root rm -rf "$stage"; return 1; }
    run_as_root chmod -R u=rwX,go=rX "$stage" || { run_as_root rm -rf "$stage"; return 1; }

    run_as_root rm -rf "$previous"
    if [ -d "$PRIV_SNAPSHOT/harness" ]; then
        if ! run_as_root mv "$PRIV_SNAPSHOT/harness" "$previous"; then
            # Could not move the installed code aside.  Leave it exactly as it
            # is: an old helper still works, a half-replaced one does not.
            run_as_root rm -rf "$stage"
            return 1
        fi
    fi
    if ! run_as_root mv "$stage" "$PRIV_SNAPSHOT/harness"; then
        run_as_root mv "$previous" "$PRIV_SNAPSHOT/harness" 2>/dev/null
        run_as_root rm -rf "$stage"
        return 1
    fi
    run_as_root rm -rf "$previous"

    local wrapper
    wrapper="$(mktemp)"
    cat > "$wrapper" <<WRAPPER
#!/bin/sh
# Installed by pytest.sh - do not edit, regenerated on every run.
# Runs the reboot/autologin helper from a root-owned snapshot so the
# passwordless sudo grant can never point at user-writable code.
set -eu
cd "$PRIV_SNAPSHOT" || exit 1
if [ -x /usr/bin/python3 ]; then
    PY=/usr/bin/python3
else
    PY=python3
fi
exec "\$PY" -B -s -m harness.reboot "\$@"
WRAPPER
    run_as_root install -m 0755 -o root -g root "$wrapper" "$PRIV_BIN" || { rm -f "$wrapper"; return 1; }
    rm -f "$wrapper"
}

if $NEEDS_REBOOT_SETUP; then
    echo ""
    echo "Setting up passwordless sudo for reboot/autologin (helper: $PRIV_BIN)."
    echo "You will be prompted for your sudo password once."
    echo ""

    if ! install_privileged_helper; then
        echo "Warning: could not install the privileged helper." >&2
        echo "Reboot tests will not be able to reboot unattended." >&2
    else
        # Build the rule, validate it, and only then install it.
        sudoers_tmp="$(mktemp)"
        cat > "$sudoers_tmp" <<SUDOERS
# Installed by pytest.sh for the GUI test harness; regenerated on every run.
# Three grants, all fixed absolute paths with no wildcards:
#   * the root-owned helper (reboot, autologin, state and unit cleanup)
#   * an orderly reboot, kept so a reboot is still possible if the helper
#     snapshot is missing (reboot only - it executes no user code)
#   * restarting the power daemon, which the brightness/graphics tests do
Defaults env_reset
$USER ALL=(root) NOPASSWD: $PRIV_BIN
$USER ALL=(root) NOPASSWD: /usr/bin/systemctl reboot
$USER ALL=(root) NOPASSWD: /usr/bin/systemctl restart com.system76.PowerDaemon.service
SUDOERS
        if run_as_root visudo -cf "$sudoers_tmp" >/dev/null 2>&1; then
            run_as_root install -m 0440 -o root -g root "$sudoers_tmp" "$SUDOERS_FILE"
            CREATED_SUDOERS=true
            export GUI_TESTING_SETUP_DONE=1
        else
            echo "Warning: the sudoers rule failed visudo validation; not installed." >&2
            echo "Reboot tests will not be able to reboot unattended." >&2
            if run_as_root test -e "$SUDOERS_FILE"; then
                echo "Stale rule still present: sudo rm -f $SUDOERS_FILE" >&2
            fi
        fi
        rm -f "$sudoers_tmp"
    fi

    # A run that reboots the machine has to be able to get its session back, and
    # both halves of that promise come from this grant: the reboot itself, and
    # the autologin that lets the resume unit start on the next boot.  Every
    # failure above is only a warning, so without a check here a run started
    # where sudo cannot prompt (over ssh, from a cron/timer unit, from a TTY with
    # no sudo rights) carries on, reboots into a greeter it cannot get past, and
    # is torn down by the boot-time recovery unit as a crashed run - while the
    # run itself goes on believing it has the privileges it never got.  Observed
    # 2026-12-11: "[setup_autologin] enabled=False reason=could not write
    # /etc/gdm3/custom.conf" followed by a successful polkit-authorized
    # "systemctl reboot", after which nothing could resume the run.
    if ! $CREATED_SUDOERS; then
        if sudo -n "$PRIV_BIN" status >/dev/null 2>&1; then
            echo "note: could not refresh the helper, but the grant from an earlier run works; using it."
            CREATED_SUDOERS=true
            export GUI_TESTING_SETUP_DONE=1
        elif [[ "${GUI_TESTING_ALLOW_UNPRIVILEGED:-}" == "1" ]]; then
            echo "WARNING: continuing with no privileged grant (GUI_TESTING_ALLOW_UNPRIVILEGED=1)." >&2
            echo "         Reboot tests will fail instead of stranding the run." >&2
        else
            {
                echo ""
                echo "Refusing to start: this run reboots the machine and cannot put it back."
                echo "  * the passwordless grant for $PRIV_BIN could not be installed"
                echo "    (sudo needs a password, and this environment cannot answer it)"
                echo "  * autologin, linger, the display manager and the reboot all go through it"
                echo ""
                echo "Start the run where sudo can prompt once - a desktop terminal or a TTY:"
                echo "  cd $SCRIPT_DIR && ./pytest.sh ${PYTEST_ARGS[*]:-}"
                echo "To run anyway, without the reboot-capable tests being able to"
                echo "resume, set GUI_TESTING_ALLOW_UNPRIVILEGED=1."
            } >&2
            exit 1
        fi
    fi

    if $CREATED_SUDOERS; then
        # Two different kinds of root here.  The narrow grant lets the run use
        # the helper; general root lets it *install* root-owned files.  A run
        # started where sudo cannot prompt has the first and not the second,
        # which is fine exactly when --setup-only (or an earlier run) already put
        # those files in place.  So: install what we can, and check for what we
        # cannot instead of assuming it is there.
        if sudo -n true 2>/dev/null; then
            run_as_root mkdir -p /var/lib/gui-testing
            run_as_root chmod 755 /var/lib/gui-testing
        elif [[ ! -d /var/lib/gui-testing ]]; then
            echo "Refusing to start: /var/lib/gui-testing does not exist and this" >&2
            echo "environment cannot create it.  Run ./pytest.sh --setup-only from a" >&2
            echo "terminal where sudo can prompt." >&2
            exit 1
        fi

        # Verify the grant actually works before relying on it.
        if ! sudo -n "$PRIV_BIN" status > /dev/null 2>&1; then
            echo "Warning: passwordless sudo verification failed. Reboot tests may not work." >&2
        fi

        # Enable autologin (now passwordless).  This is not a nicety: the resume
        # unit is wanted by graphical-session.target, so a reboot with no
        # autologin ends the run at a greeter.
        if ! sudo -n "$PRIV_BIN" enable; then
            echo "Refusing to start: autologin could not be enabled, so a rebooted run" >&2
            echo "could not resume.  Fix the display-manager setup (or run with" >&2
            echo "GUI_TESTING_ALLOW_UNPRIVILEGED=1 to accept that reboot tests fail)." >&2
            exit 1
        fi

        # Install the boot-time recovery unit.  On every later boot it checks
        # for a fresh "run in progress" marker; when there is none it revokes
        # the sudoers rule, restores the display-manager config, deletes
        # resume units, and disables itself.  This is the guarantee that a
        # crashed or interrupted run can never leave the machine needing a
        # reinstall.  While hand-debugging a run you are about to resume,
        # "sudo $PRIV_BIN keep-setup on" makes recovery leave everything alone;
        # "keep-setup status" says which of the two it will do.
        recover_script="$(mktemp)"
        recover_unit="$(mktemp)"
        if python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from harness.reboot.recovery import build_recover_script, build_recover_unit; open(sys.argv[2], "w").write(build_recover_script()); open(sys.argv[3], "w").write(build_recover_unit())' "$SCRIPT_DIR" "$recover_script" "$recover_unit"; then
            run_as_root install -m 0755 -o root -g root "$recover_script" /usr/local/libexec/gui-testing-recover \
                || echo "note: could not refresh the recovery script." >&2
            run_as_root install -m 0644 -o root -g root "$recover_unit" /etc/systemd/system/gui-testing-recover.service \
                || echo "note: could not refresh the recovery unit." >&2
            run_as_root systemctl daemon-reload || true
            run_as_root systemctl enable gui-testing-recover.service \
                || echo "note: could not (re)enable gui-testing-recover.service." >&2
        else
            echo "Warning: could not generate the recovery script; boot-time recovery unavailable." >&2
        fi
        rm -f "$recover_script" "$recover_unit"

        # Whether it was just installed or left over from --setup-only, the
        # backstop has to actually be in effect: it is the only thing that
        # cleans up after a run that dies without cleaning up after itself.
        if ! systemctl is-enabled gui-testing-recover.service >/dev/null 2>&1; then
            echo "Refusing to start: gui-testing-recover.service is not enabled, and this" >&2
            echo "environment cannot install it (no general root).  Without it, a run that" >&2
            echo "dies leaves the sudoers grant and autologin armed on the machine." >&2
            echo "Run ./pytest.sh --setup-only from a terminal where sudo can prompt." >&2
            exit 1
        fi
    fi

    # --- Safety net for the duration of the run ---
    # A GPU driver Oops does not just fail a test: with interrupts disabled the
    # machine stops responding entirely, so resume never runs and the run waits
    # for someone to press the power button (observed on Pop!_OS 22.04 with
    # nvidia-open 595 unbinding the dGPU under Xorg).  Panicking on an Oops
    # turns that into a reboot the resume unit picks up in seconds.  Linger
    # keeps the test user's systemd manager - and with it the run - alive when
    # the display server goes away, which a discrete-GPU power toggle requires.
    # Both are recorded by the helper and undone by the cleanup below, or by the
    # boot-time recovery unit if this run dies without cleaning up.
    if [[ -x "$PRIV_BIN" ]]; then
        # Print what the helper actually did rather than asserting it worked: the
        # guard's sysctls do not survive a reboot, so an earlier arming's state file
        # used to make this report "Armed" on a machine reading kernel.panic=0.  The
        # helper now checks the values and says which ones it had to put back.
        if guard_report=$(sudo -n "$PRIV_BIN" kernel-guard on 2>&1); then
            echo "Kernel guard: ${guard_report}"
        else
            echo "Note: could not arm the kernel guard; a driver oops may freeze the machine." >&2
            echo "  ${guard_report}" >&2
        fi
        if sudo -n "$PRIV_BIN" linger on "$(id -un)" >/dev/null 2>&1; then
            echo "Enabled linger for $(id -un): the run survives a display-server restart."
        else
            echo "Note: could not enable linger; stopping the display server would end the run." >&2
        fi
        # A live run wants the boot-time recovery back as its backstop, so the
        # flag that suppresses it (--setup-only, or set by hand while debugging a
        # box) is cleared here.  Without this, a box armed for debugging and then
        # used for a run keeps the suppression, and a run that dies mid-flight
        # leaves the sudoers grant and autologin behind on every later boot.
        sudo -n "$PRIV_BIN" keep-setup off >/dev/null 2>&1 || true
    fi

    # --- Arm-only mode: everything above, no tests, nothing undone ---
    # The privileged half of a run setup is the only part that needs a
    # password.  Doing it here, once, from a terminal where sudo can ask, is
    # what lets the run itself be started afterwards from somewhere that cannot
    # answer a prompt at all (ssh, a timer unit) - see the refusal above.  The
    # cleanup trap below is deliberately not installed in this mode: leaving the
    # grant, autologin, linger and the kernel guard armed is the whole point.
    # The boot-time recovery unit is still the backstop: it revokes all of it on
    # the next boot when no run marker is present, so an armed machine that
    # nobody uses is not armed forever.
    if $SETUP_ONLY; then
        # A box left armed between runs is also a box whose operator may reboot it
        # by hand - to change a kernel argument, to recover from a frozen driver, or
        # to get round a machine that stopped responding.  The boot-time recovery
        # reads "no live run at boot" as "this run is over" and tears the grant,
        # autologin and resume units down, which is what ended the 2026-12-11 COSMIC
        # run: a manual reboot, then "no sudo access" on resume.  While setup is
        # armed on purpose and no run is running, tell recovery to hold.  Starting a
        # real run clears it again (above), and --cleanup clears it too.
        if [[ -x "$PRIV_BIN" ]] && sudo -n "$PRIV_BIN" keep-setup on >/dev/null 2>&1; then
            echo "keep-setup: armed. A reboot with no run in progress will leave this"
            echo "setup alone; starting a run or ./pytest.sh --cleanup turns that off."
        fi
        echo ""
        # Report what is armed by reading the machine, not by remembering what this
        # script tried.  Two --setup-only runs on the COSMIC box of 2026-12-14 each
        # exited 0 and printed "armed and left that way" on a machine whose grant was
        # never installed, because the GUI preflight above had returned first; the
        # next boot then found nothing to recover and the operator had no way to see
        # that from the summary.  Arming is the entire product of --setup-only, so if
        # it is not there, that is a failure and not a note.
        armed=true
        if [[ -e "$SUDOERS_FILE" ]] && sudo -n "$PRIV_BIN" status >/dev/null 2>&1; then
            echo "  sudoers grant: installed and working ($PRIV_BIN)"
        else
            echo "  sudoers grant: NOT installed" >&2
            armed=false
        fi
        if systemctl is-enabled gui-testing-recover.service >/dev/null 2>&1; then
            echo "  boot-time recovery unit: enabled"
        else
            echo "  boot-time recovery unit: NOT enabled" >&2
            armed=false
        fi
        if sudo -n "$PRIV_BIN" status 2>/dev/null | grep -Eq '"passwordless_sudo":[[:space:]]*true'; then
            echo "  autologin/linger as recorded by the helper: armed"
        else
            echo "  autologin/linger as recorded by the helper: not confirmed" >&2
            armed=false
        fi
        if $armed; then
            echo ""
            echo "Setup only: helper, sudoers grant, autologin, linger and the kernel guard"
            echo "are armed and left that way.  Start the run with"
            echo "  cd $SCRIPT_DIR && ./pytest.sh ${PYTEST_ARGS[*]:-}"
            echo "Undo this with: ./pytest.sh --cleanup"
            exit 0
        fi
        echo ""
        echo "--setup-only did not arm this machine.  Nothing above is in effect, so a" >&2
        echo "run started from here cannot reboot and come back." >&2
        exit 1
    fi

    # Cleanup function: restore autologin + remove the sudoers rule.
    cleanup() {
        echo ""
        # A reboot the run asked for also stops this script, and the trap used to
        # dismantle the very things the next boot needs to carry on: autologin,
        # and the resume unit itself.  Observed 2026-12-11, two seconds after the
        # run's own "systemctl reboot": "autologin restored: True; resume unit
        # removed: True", after which nothing could resume the run.  So while a
        # reboot this boot requested is still in flight, leave everything armed:
        # the resumed run restores it at its end, and the boot-time recovery unit
        # is the backstop if that end never arrives.
        if python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from harness.reboot.system import reboot_requested_this_boot; sys.exit(0 if reboot_requested_this_boot() else 1)' "$SCRIPT_DIR"; then
            echo "Reboot in flight: leaving autologin, linger, the kernel guard, the grant and the resume unit armed."
            return 0
        fi
        echo "Cleaning up reboot test setup..."
        # Undo the safety net first: both grants need the sudoers rule that the
        # next two commands remove.
        sudo -n "$PRIV_BIN" kernel-guard off >/dev/null 2>&1 || true
        sudo -n "$PRIV_BIN" linger off "$(id -un)" >/dev/null 2>&1 || true
        sudo -n "$PRIV_BIN" restore 2>/dev/null || true
        sudo -n "$PRIV_BIN" cleanup 2>/dev/null || true
        # Restore idle/lock settings
        python3 -c "from harness.reboot import restore_idle; restore_idle()" 2>/dev/null || true
        # Restore original graphics mode if tests changed it.  A switch is
        # only a config write until rebooted, so reboot when one was issued.
        python3 -c "
from handlers.system76_power import System76Power
from handlers.system76_power.power_state import restore_original_graphics_mode
h = System76Power()
if restore_original_graphics_mode(h):
    from harness.reboot.system import reboot, wait_for_boot
    # require_session=False: this reboot is the end of the run, autologin has
    # been restored by now, and a run that is over has nothing to resume.
    reboot(None, require_session=False)
    wait_for_boot(None)
" 2>/dev/null || true
        # Restore brightness to max (tests may leave it at min).
        python3 -c "from harness.brightness import BrightnessHandler; BrightnessHandler().brightness_up_to_max()" 2>/dev/null || true
        # Clean up persistent reboot markers.
        rm -f "$SCRIPT_DIR"/artifacts/*/reboot-marker 2>/dev/null || true
    }
    trap cleanup EXIT
fi

# --- Space preflight ---
# Evidence is written continuously across every boot - screenshots, Set-of-Mark
# sheets, command records - and a run cannot stop to complain when the disk
# fills: the artifact write fails inside whatever test was interesting, and that
# is the evidence you lose.  Measured on the test box, a full switchable-graphics
# run is 146-223 MB uncompressed (47-50 MB compressed), so this asks for room for
# several runs and refuses rather than starting one that goes blind partway.
# GUI_TESTING_MIN_FREE_MB=0 turns the check off for a short exploratory run.
ARTIFACTS_ROOT="${GUI_TESTING_ARTIFACTS:-$SCRIPT_DIR/artifacts}"
MIN_FREE_MB="${GUI_TESTING_MIN_FREE_MB:-1000}"
if [[ "$MIN_FREE_MB" != "0" ]]; then
    probe="$ARTIFACTS_ROOT"
    while [[ ! -d "$probe" && "$probe" != "/" ]]; do probe="$(dirname "$probe")"; done
    avail_mb="$(df -Pk "$probe" 2>/dev/null | awk 'NR==2 {print int($4/1024)}')"
    if [[ -n "$avail_mb" && "$avail_mb" -lt "$MIN_FREE_MB" ]]; then
        {
            echo "Refusing to start: $avail_mb MB free on the filesystem holding $probe,"
            echo "below the $MIN_FREE_MB MB a run needs for its evidence."
            echo "  Free space, point GUI_TESTING_ARTIFACTS at a larger filesystem, or"
            echo "  set GUI_TESTING_MIN_FREE_MB=0 to start anyway (a full disk loses the"
            echo "  artifacts of whichever test was running when it filled)."
        } >&2
        exit 1
    fi
    echo "Space preflight: $avail_mb MB free on the artifacts filesystem (needs $MIN_FREE_MB MB)."
fi

# --- Activate venv and run pytest ---
# shellcheck source=/dev/null
source "$VENV_DIR/bin/activate"

# Disable idle blanking / screen locking / idle suspend for the duration of the
# run.  conftest.py repeats this for resumed runs (it is idempotent), and the
# generated resume script re-applies it before pytest starts.  disable_idle()
# returns a structured report: applied keys with their read-back values and
# explicit errors (e.g. an unreachable session bus), so "applied 0" can no
# longer hide a protection that never took effect.
python3 -c "
from harness.reboot import save_idle_state, disable_idle
s = save_idle_state()
r = disable_idle()
print('idle backend:', s.get('desktop'), '| applied:', len(r['applied']), '| readback_ok:', r['readback_ok'])
for e in r['errors']:
    print('idle ERROR:', e)
if not r['applied'] or r['readback_ok'] is False:
    print('WARNING: idle protection is NOT active — GUI tests may hit a locked screen')
"

# Do NOT exec: the EXIT trap (cleanup) must run on normal completion.  A hard
# reboot mid-run still kills this shell before any trap can fire; the boot-time
# recovery unit installed above covers that case.
if [[ ${#PYTEST_ARGS[@]} -eq 0 ]]; then
    echo "Running all tests (verbose)..."
    pytest -vv -s
    status=$?
else
    echo "Running: pytest -vv ${PYTEST_ARGS[*]}"
    pytest -vv -s "${PYTEST_ARGS[@]}"
    status=$?
fi
exit "$status"
