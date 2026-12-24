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
# Everything that decides a verdict, in the same order conftest._code_digest hashes it.
DIGEST_PATHS=(harness handlers workflows scripts probes tests conftest.py pytest.ini pyproject.toml setup.sh pytest.sh)

for host in "$@"; do
    echo "== $host"
    rsync -a -c --delete \
        --exclude '/.venv' --exclude '/artifacts' --exclude '/config.json' --exclude '/.git' \
        --exclude '__pycache__' \
        "$REPO/" "$host:gui-testing/"

    # Prove it, rather than trusting rsync's exit code: compare the digest of the code on the box
    # with the digest here.  A bundle's `code_digest` is computed the same way, so the number this
    # prints is the number the run will record.
    remote="$(ssh -o ConnectTimeout=25 -o ConnectionAttempts=3 "$host" \
        "cd gui-testing && python3 - <<'PY'
import hashlib, pathlib
root = pathlib.Path('.')
paths = '''${DIGEST_PATHS[*]}'''.split()
# Same suffix set and same ordering as conftest._code_digest, or the two numbers mean different
# things: conftest._digest_dir_files is the definition this mirrors.
SUFFIXES = ('.py', '.sh')
def dir_files(base):
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob('*') if p.suffix in SUFFIXES and '__pycache__' not in p.parts)
files = []
for name in paths:
    base = root / name
    if base.is_dir():
        files += dir_files(base)
    elif base.is_file():
        files.append(base)
digest = hashlib.sha256()
for path in files:
    digest.update(f'{path.as_posix()}\0{path.stat().st_size}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n'.encode())
print(f'{len(files)} {digest.hexdigest()[:16]}')
PY")"
    local_digest="$(python3 - "$REPO" "${DIGEST_PATHS[@]}" <<'PY'
import hashlib, pathlib, sys
root = pathlib.Path(sys.argv[1])
SUFFIXES = ('.py', '.sh')
def dir_files(base):
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob('*') if p.suffix in SUFFIXES and '__pycache__' not in p.parts)
files = []
for name in sys.argv[2:]:
    base = root / name
    if base.is_dir():
        files += dir_files(base)
    elif base.is_file():
        files.append(base)
digest = hashlib.sha256()
for path in files:
    data = path.read_bytes()
    rel = path.relative_to(root).as_posix()
    digest.update(f"{rel}\0{path.stat().st_size}\0{hashlib.sha256(data).hexdigest()}\n".encode())
print(f"{len(files)} {digest.hexdigest()[:16]}")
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
