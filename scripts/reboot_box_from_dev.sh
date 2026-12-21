#!/usr/bin/env bash
# Reboot a test box from the dev workstation: one command, password on stdin, waits for the
# box to come back and says whether anyone is logged in.
#
#   ~/reboot-box.sh 10.17.90.167
#   ~/reboot-box.sh 10.17.90.167 --abrupt          # kernel reboot(2) if graceful fails
#   REBOOT_PASS=... ~/reboot-box.sh 10.17.90.167 --check    # report, do not reboot
#
# It ssh's in and runs ~/reboot_box.sh on the target (the same file this repository ships at
# scripts/reboot_box.sh, deployed to each box).  The password travels on stdin to that script,
# so it is not written to disk and does not appear in the target's process list.  It is read
# from REBOOT_PASS when set (for non-interactive use) and prompted for otherwise.
#
# This script only ever reboots the host you name.  The remote script has its own guard that
# refuses to run on a 192.168.* machine, so the dev workstation cannot reboot itself by accident.
set -u

USER_NAME=${BOX_USER:-system76}
REMOTE=~/reboot_box.sh
ARGS=()
HOSTS=()
WAIT=900

while [ $# -gt 0 ]; do
  case "$1" in
    --user) USER_NAME=$2; shift ;;
    --abrupt|--check) ARGS+=("$1") ;;
    --no-wait) WAIT=0 ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) HOSTS+=("$1") ;;
  esac
  shift
done

if [ ${#HOSTS[@]} -eq 0 ]; then
  echo "usage: $(basename "$0") <host> [--user NAME] [--abrupt] [--check] [--no-wait]" >&2
  exit 2
fi

PASSWORD=${REBOOT_PASS:-}
if [ -z "$PASSWORD" ]; then
  read -rs -p "sudo password for $USER_NAME@${HOSTS[0]} (blank to try sudoers only): " PASSWORD
  echo
fi

for HOST in "${HOSTS[@]}"; do
  echo "=== $HOST ==="
  before=$(timeout 20 ssh -o ConnectTimeout=8 "$USER_NAME@$HOST" \
           'hostname; cat /proc/sys/kernel/random/boot_id' 2>&1 | tr '\n' ' ')
  echo "before: $before"

  if [ -n "$PASSWORD" ]; then
    # No -t: the password is piped on stdin, and a tty would take that channel instead.
    printf '%s\n' "$PASSWORD" | timeout 120 ssh -o ConnectTimeout=8 "$USER_NAME@$HOST" \
      "bash ~/reboot_box.sh --pass-stdin ${ARGS[*]:-}" 2>&1 | tail -12
  else
    timeout 60 ssh -o ConnectTimeout=8 "$USER_NAME@$HOST" \
      "bash ~/reboot_box.sh ${ARGS[*]:-}" 2>&1 | tail -12
  fi
  rc=${PIPESTATUS[0]:-$?}

  if [ "$WAIT" = 0 ] || printf '%s' "${ARGS[*]:-}" | grep -q -- '--check'; then
    continue
  fi
  echo "waiting up to ${WAIT}s for $HOST to answer ssh again"
  deadline=$(( $(date +%s) + WAIT ))
  down=0
  while [ "$(date +%s)" -lt "$deadline" ]; do
    sleep 15
    if timeout 12 ssh -o ConnectTimeout=8 "$USER_NAME@$HOST" true 2>/dev/null; then
      after=$(timeout 20 ssh -o ConnectTimeout=8 "$USER_NAME@$HOST" \
              'cat /proc/sys/kernel/random/boot_id; loginctl list-sessions --no-legend 2>/dev/null | wc -l' \
              2>&1 | tr '\n' ' ')
      echo "back up: $after  (second number = sessions; 0 means nobody is logged in yet)"
      echo "old boot: $before"
      break
    fi
    down=1
  done
  if [ "$down" = 1 ] && ! timeout 12 ssh -o ConnectTimeout=8 "$USER_NAME@$HOST" true 2>/dev/null; then
    echo "$HOST did not come back within ${WAIT}s" >&2
  fi
done
unset PASSWORD
