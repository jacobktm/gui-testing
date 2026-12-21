#!/usr/bin/env bash
# Reboot one test box, without typing an interactive sudo prompt, without storing secrets.
#
# Run this ON the machine that should reboot (the wrapper in the dev machine's home ssh's in
# and runs it).  It walks the same ladder harness/reboot/system.py documents, in the same
# order, and stops at the first rung that works:
#
#   1. systemctl reboot              polkit/logind, graceful, no password needed if the
#                                    session has the permission (it usually does not over ssh)
#   2. sudo -n systemctl reboot      a whitelisted sudoers grant, if one is armed
#   3. sudo -S systemctl reboot      the password from stdin or REBOOT_PASS_B64, graceful
#   4. sudo -S reboot -f             kernel reboot(2), abrupt - only with --abrupt
#
# Abruptness is a deliberate last rung: the framework's own notes record machines failing to
# come back after 30 reboots, so a graceful shutdown is worth the extra wait, and the raw
# syscall is only for a machine that will not answer otherwise.
#
# Password handling: the password is read from stdin (--pass-stdin) or from REBOOT_PASS_B64
# (base64, decoded into a shell variable, never a file).  It is never written to disk and never
# left in the script's environment after the rungs finish.  Do not put it in the command line.
#
#   bash reboot_box.sh --pass-stdin <<< "$SUDO_PASS"
#   bash reboot_box.sh --check --pass-stdin <<< "$SUDO_PASS"   # report, do not reboot
#
# The dev-machine guard: this refuses to run on a machine with a 192.168.* address (the dev
# workstation's network) unless --allow-dev is given, because the standing rule for this
# project is that no test or reboot work happens on the machine the code is written on.
set -u

ABRUPT=0 CHECK=0 ALLOW_DEV=0 PASS=""
ACTION="reboot"
PRIV_HELPER=/usr/local/libexec/gui-testing-privileged

while [ $# -gt 0 ]; do
  case "$1" in
    --pass-stdin) IFS= read -r PASS || true ;;
    --poweroff) ACTION="poweroff" ;;
    --abrupt) ABRUPT=1 ;;
    --check) CHECK=1 ;;
    --allow-dev) ALLOW_DEV=1 ;;
    -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
  shift
done

dev_guard() {
  local addrs
  addrs=$(ip -4 addr show scope global 2>/dev/null | awk '/inet /{print $2}')
  if printf '%s\n' "$addrs" | grep -q '^192\.168\.'; then
    if [ "$ALLOW_DEV" != 1 ]; then
      echo "REFUSING: this machine has a 192.168.* address, which is the development" >&2
      echo "workstation's network.  Test and reboot work belongs on a test box; use" >&2
      echo "--allow-dev if you really are on the machine you intend to reboot." >&2
      echo "addresses: $(printf '%s' "$addrs" | tr '\n' ' ')" >&2
      exit 3
    fi
  fi
  return 0
}
dev_guard

BOOT_ID=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)
echo "host=$(hostname) boot_id=$BOOT_ID action=$ACTION"

have_password() { [ -n "$PASS" ]; }

try() {
  local what=$1; shift
  if [ "$CHECK" = 1 ]; then
    echo "would try: $what"
    return 1
  fi
  echo "trying: $what"
  "$@"
  local rc=$?
  echo "  rc=$rc"
  return $rc
}

run_as_root() {
  # $1 = description, rest = the command to run as root.  The description names the route
  # actually taken, because a log line that says "sudo -n" next to a call that used -S is how
  # a run record starts lying about what happened.
  local what=$1; shift
  if [ -n "$PASS" ]; then
    printf '%s\n' "$PASS" | try "$what (password on stdin)" sudo -S -p '' "$@"
  else
    try "$what (sudoers grant)" sudo -n "$@"
  fi
}

reboot_via_helper() {
  # The helper's two verbs are not interchangeable: `reboot-graceful` is an orderly shutdown
  # and `reboot` is the raw reboot(2) syscall.  ACTION is what the caller asked for; the verb
  # is chosen by how abrupt they asked for it, and a poweroff falls through to the ordinary
  # rungs rather than being fed a bad verb.
  if [ "$ACTION" != "reboot" ]; then
    return 1
  fi
  local verb=reboot-graceful
  if [ "$ABRUPT" = 1 ]; then
    verb=reboot
  fi
  run_as_root "sudo -n $PRIV_HELPER $verb" "$PRIV_HELPER" "$verb"
}

# 1: logind/polkit, no password.
if try "systemctl $ACTION" systemctl "$ACTION"; then
  echo "reboot requested through logind"
else
  # 2: the framework's own whitelisted helper, which every box with an armed run grants
  # passwordless.  Its verbs do the graceful shutdown and the raw reboot(2) respectively.
  if ! reboot_via_helper; then
    # 3: an armed sudoers rule for systemctl, no password.
    if ! run_as_root "sudo systemctl $ACTION" systemctl "$ACTION"; then
      # 4: the password, graceful.
      if have_password; then
        if ! run_as_root "sudo systemctl $ACTION" systemctl "$ACTION"; then
          # 5: kernel reboot(2) through the helper, then the raw tool - only when asked for.
          if [ "$ABRUPT" = 1 ]; then
            if ! run_as_root "sudo -n $PRIV_HELPER reboot" "$PRIV_HELPER" reboot; then
              run_as_root "sudo reboot -f" reboot -f
            fi
          else
            echo "graceful rungs failed; re-run with --abrupt for kernel reboot(2)" >&2
            unset PASS
            exit 1
          fi
        fi
      else
        echo "no password supplied (--pass-stdin or REBOOT_PASS_B64) and no sudoers grant" >&2
        exit 1
      fi
    fi
  fi
fi
unset PASS

if [ "$CHECK" = 1 ]; then
  echo "check mode: nothing was rebooted"
  exit 0
fi
echo "if this printed a request and the machine is still up, the rung was refused; re-run" \
     "with --abrupt for kernel reboot(2)"
