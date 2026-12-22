#!/usr/bin/env bash
# Build standalone programs with Docker: ./build-docker.sh [linux|windows|all]
# Results land in dist/. macOS cannot be built in Docker (see .github/workflows/build.yml).
set -euo pipefail
cd "$(dirname "$0")"
target="${1:-all}"

# The icon is drawn by the script itself (needs PySide6 on this machine).
python3 merithud.py --write-icon build/icon.png
python3 merithud.py --write-icon build/icon.ico

# The ReShade add-on, packed into the Windows program (MinGW in a Debian container).
addon() {
  echo "== building the ReShade add-on"
  docker run --rm -v "$PWD/reshade-addon":/src -w /src debian:bookworm-slim bash -c \
    "apt-get update -qq && apt-get install -y -qq g++-mingw-w64-x86-64-posix >/dev/null && ./build.sh && chown -R $(id -u):$(id -g) dist"
}

build() {
  echo "== building $1"
  DOCKER_BUILDKIT=1 docker build -f "packaging/Dockerfile.$1" --output type=local,dest=dist .
}

case "$target" in
  linux) build linux ;;
  windows) addon; build windows ;;
  all) addon; build linux; build windows ;;
  *) echo "usage: $0 [linux|windows|all]" >&2; exit 2 ;;
esac
ls -lh dist/
