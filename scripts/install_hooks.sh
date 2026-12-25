#!/usr/bin/env bash
# scripts/install_hooks.sh — point git at the tracked hooks/ directory, so hooks/pre-commit validates every
# commit locally.  Nothing here is hosted and nothing runs on a lab box: boxes do not commit, and this project
# deliberately has no CI - the hook header states why and refuses a .github/ directory.
#
# Usage:
#   ./scripts/install_hooks.sh              # install (idempotent)
#   ./scripts/install_hooks.sh --uninstall  # go back to git's default (.git/hooks, samples only)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(git -C "$SCRIPT_DIR" rev-parse --show-toplevel)"

if [[ "${1:-}" == "--uninstall" ]]; then
    git -C "$ROOT" config --unset core.hooksPath 2>/dev/null || true
    echo "core.hooksPath unset: git uses .git/hooks again (only the shipped samples are there)."
    exit 0
fi
if [[ "${1:-}" != "" ]]; then
    echo "usage: $(basename "$0") [--uninstall]" >&2
    exit 2
fi

if [[ ! -f "$ROOT/hooks/pre-commit" ]]; then
    echo "$ROOT/hooks/pre-commit is missing - nothing to install." >&2
    exit 1
fi
chmod +x "$ROOT/hooks/pre-commit"
git -C "$ROOT" config core.hooksPath hooks

echo "installed: core.hooksPath = $(git -C "$ROOT" config --get core.hooksPath)"
if [[ -x "$ROOT/hooks/pre-commit" ]]; then
    echo "  hooks/pre-commit is executable and will run on every commit from this clone."
else
    echo "  hooks/pre-commit is NOT executable - git will not run it." >&2
    exit 1
fi
echo "Gates: compiles, bash -n, import resolution (fatal); names/attributes (WARNING only)."
echo "Skip one commit's validation with: git commit --no-verify"
echo "This is per-clone config: run this script once in every checkout."
