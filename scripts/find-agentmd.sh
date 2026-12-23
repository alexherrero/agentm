#!/usr/bin/env bash
# find-agentmd.sh <build-dir> — print the agentmd that belongs to this tree.
#
# The verify scripts run session hooks, which live in agentmd (task 214), and
# each must run this tree's and never whatever is on PATH: that is the installed
# release, with older hooks. In order: $AGENTMD (check-all.sh and CI build it
# from this tree), the binary of the release this script sits in, or a build of
# the checkout into <build-dir>, which the caller owns and removes.
#
# Exit 1, with the reason on stderr, when there is none to be had.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -n "${AGENTMD:-}" ] && [ -x "$AGENTMD" ]; then
  printf '%s\n' "$AGENTMD"
elif [ -x "$REPO/bin/agentmd" ]; then
  printf '%s\n' "$REPO/bin/agentmd"
elif command -v go >/dev/null 2>&1; then
  out="$(cd "${1:?build dir}" && pwd)/agentmd" || exit 1  # absolute: go -C moves
  go -C "$REPO/daemon" build -o "$out" ./cmd/agentmd >&2 || exit 1
  printf '%s\n' "$out"
else
  echo "find-agentmd: \$AGENTMD names no binary, $REPO is not a release, and Go is not on PATH to build one" >&2
  exit 1
fi
