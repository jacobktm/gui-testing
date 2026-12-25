#!/usr/bin/env bash
# Deploy this checkout to a lab box, and prove afterwards that the box has this code.
#
# Why a script and not an rsync typed into a shell: the tree used to be copied with
#
#     rsync -a --exclude artifacts ...
#
# and an unanchored rsync pattern matches **any path component**, so it also excluded
# `harness/artifacts/`.  Measured on 10.17.91.235 on 2026-12-22: that box had been running a
# December 11 `harness/artifacts/store.py` while its checkout of everything else was current, and
# the first symptom was an import error for a helper the tests asked for.  Two consequences are
# baked in here: patterns are anchored to the repository root (`/artifacts`), and the copy is
# compared by checksum (`-c`), because mtime comparison once skipped a file that had been fixed
# locally and the box then ran the old one while the checkout said otherwise.
#
# Usage: scripts/deploy.sh system76@10.17.90.120 [more hosts...]
set -euo pipefail

if [[ $# -lt 1 ]]; then
    echo "usage: $0 <user@host> [more hosts...]" >&2
    exit 2
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

ALLOW_BUSY=0
HOSTS=()
for arg in "$@"; do
    if [[ "$arg" == "--allow-busy" ]]; then
        ALLOW_BUSY=1
    else
        HOSTS+=("$arg")
    fi
done
if [[ ${#HOSTS[@]} -eq 0 ]]; then
    echo "usage: $0 [--allow-busy] <user@host> [more hosts...]" >&2
    exit 2
fi

for host in "${HOSTS[@]}"; do
    echo "== $host"

    # Never copy code onto a box that is running a suite: the run would execute the
    # old tree and the new one in the same bundle, and its digest would be a lie.  The
    # box answers this question itself, through its own `recovery.suite_is_running()` -
    # the marker rule is one idea and lives in one place, which is the same reason the
    # digest check below runs the same module on both sides.  An older checkout without
    # that function cannot answer, and says so instead of being assumed idle.
    live="$(ssh -o ConnectTimeout=25 -o ConnectionAttempts=3 "$host" \
        "cd gui-testing && python3 - <<'PY'
try:
    from harness.reboot.recovery import suite_is_running
except Exception as exc:
    print('UNKNOWN ' + str(exc))
    raise SystemExit(0)
marker = suite_is_running()
if marker:
    print('LIVE ' + str(marker.get('run_dir', '?')))
else:
    print('IDLE')
PY" 2>/dev/null || true)"
    case "$live" in
        LIVE\ *)
            if [[ "$ALLOW_BUSY" == "1" ]]; then
                echo "   WARNING: a run is in progress on this box (${live#LIVE }) and --allow-busy was given."
            else
                echo "   REFUSING to deploy: a test run is in progress on this box:" >&2
                echo "     ${live#LIVE }" >&2
                echo "     Deploying now would run part of the old tree and part of the new one in one" >&2
                echo "     bundle.  Wait for the run, or pass --allow-busy if you know it is dead." >&2
                exit 1
            fi
            ;;
        UNKNOWN\ *)
            echo "   (could not ask the box whether a run is live: ${live#UNKNOWN })"
            ;;
        IDLE) ;;
        *)
            # No answer at all: an unreachable or uninitialised box.  rsync below is
            # what fails loudly in that case; inventing a busy verdict here once read
            # "ssh: connect to host ... No route to host" as *a run in progress* and
            # refused a deploy that could never have been the problem.
            echo "   (no answer from the box about a live run; continuing to the copy)"
            ;;
    esac

    rsync -a -c --delete \
        --exclude '/.venv' --exclude '/artifacts' --exclude '/config.json' --exclude '/.git' \
        --exclude '__pycache__' \
        "$REPO/" "$host:gui-testing/"

    # Prove it, rather than trusting rsync's exit code: compare the digest of the code on the box with the
    # digest here.  Both sides run **the same module** (`harness/artifacts/code_digest.py`), because two
    # implementations of one idea drift apart and their numbers then mean different things: until 2026-12-25
    # this script hashed `tests` in list order while conftest hashed it last, so the same 144 files gave
    # `45196523f67d5448` here and `ee31d744f2f402e1` in the run's own bundle.  The number printed below is the
    # number a run on that box records, which is the point of printing it.
    remote="$(ssh -o ConnectTimeout=25 -o ConnectionAttempts=3 "$host" \
        "cd gui-testing && python3 - <<'PY'
import sys
sys.path.insert(0, '.')
from harness.artifacts.code_digest import summary_line
print(summary_line('.'))
PY")"
    local_digest="$(python3 - "$REPO" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from harness.artifacts.code_digest import summary_line
print(summary_line(sys.argv[1]))
PY
)"
    echo "  local code:  $local_digest"
    echo "  box code:    $remote"
    if [[ "$local_digest" != "$remote" ]]; then
        echo "  MISMATCH: the box does not hold this checkout - do not trust a run there" >&2
        exit 1
    fi
    echo "  code matches"
done
