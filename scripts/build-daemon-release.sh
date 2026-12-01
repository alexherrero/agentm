#!/usr/bin/env bash
# build-daemon-release.sh — cross-compile static `agentmd` and `agentmdream`
# release archives with build metadata stamped by scripts/daemon-ldflags.sh.
#
# Usage:
#   scripts/build-daemon-release.sh --version X.Y.Z [--out DIR] [--targets "os/arch ..."]
#
# The version is the plain one it is given, never `git describe`'s: a candidate
# and the release it becomes are the same files. Each archive's line is put in
# DIR/SHA256SUMS.txt beside whatever is already listed there.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DAEMON_SRC="$REPO_ROOT/daemon"
OUT_DIR="$REPO_ROOT/dist/daemon-release"
VERSION=""
TARGETS="darwin/arm64 darwin/amd64 linux/amd64 linux/arm64 windows/amd64"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out)
      OUT_DIR="${2:?missing directory after --out}"
      shift 2
      ;;
    --version)
      VERSION="${2:?missing version after --version}"
      shift 2
      ;;
    --targets)
      TARGETS="${2:?missing target list after --targets}"
      shift 2
      ;;
    -h|--help)
      awk 'NR==1{next} /^#/{sub(/^# ?/,""); print; next} {exit}' "$0"
      exit 0
      ;;
    *)
      echo "build-daemon-release: unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "build-daemon-release: --version must be a plain X.Y.Z (got '$VERSION')" >&2
  exit 2
fi
LDFLAGS="$("$REPO_ROOT/scripts/daemon-ldflags.sh" "$REPO_ROOT" "v$VERSION")"

mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"
STAGING="$(mktemp -d "${TMPDIR:-/tmp}/agentm-daemon-release.XXXXXX")"
trap 'rm -rf "$STAGING"' EXIT

artifacts=()
for target in $TARGETS; do
  goos="${target%/*}"
  goarch="${target#*/}"
  ext=""
  if [[ "$goos" == "windows" ]]; then
    ext=".exe"
  fi
  stage="$STAGING/agentm-${VERSION}-${goos}-${goarch}"
  mkdir -p "$stage"
  echo "==> building ${goos}/${goarch} (${VERSION})"
  (
    cd "$DAEMON_SRC"
    GOOS="$goos" GOARCH="$goarch" CGO_ENABLED=0 \
      go build -ldflags "$LDFLAGS" -o "$stage/agentmd${ext}" ./cmd/agentmd
    GOOS="$goos" GOARCH="$goarch" CGO_ENABLED=0 \
      go build -ldflags "$LDFLAGS" -o "$stage/agentmdream${ext}" ./cmd/agentmdream
  )
  if [[ "$goos" == "windows" ]]; then
    archive="$OUT_DIR/agentm-${VERSION}-${goos}-${goarch}.zip"
    if command -v zip >/dev/null 2>&1; then
      (cd "$STAGING" && zip -q -r "$archive" "agentm-${VERSION}-${goos}-${goarch}")
    else
      python3 - "$STAGING" "agentm-${VERSION}-${goos}-${goarch}" "$archive" <<'PY'
import os, sys, zipfile
root, subdir, dest = sys.argv[1:]
with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
    for cur, _, files in os.walk(os.path.join(root, subdir)):
        for f in sorted(files):
            full = os.path.join(cur, f)
            zf.write(full, os.path.relpath(full, root))
PY
    fi
  else
    archive="$OUT_DIR/agentm-${VERSION}-${goos}-${goarch}.tar.gz"
    # macOS tar would add an AppleDouble file beside each one.
    COPYFILE_DISABLE=1 tar -C "$STAGING" -czf "$archive" "agentm-${VERSION}-${goos}-${goarch}"
  fi
  artifacts+=("$(basename "$archive")")
done

PYTHONDONTWRITEBYTECODE=1 python3 - "$REPO_ROOT/scripts" "$OUT_DIR" "${artifacts[@]}" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import build_release

out = Path(sys.argv[2])
for name in sys.argv[3:]:
    build_release.add_checksum(out, out / name)
PY

echo "==> release artifacts in $OUT_DIR:"
ls -lh "$OUT_DIR"
