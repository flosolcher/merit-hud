#!/usr/bin/env bash
# Build merithud.addon64 (the ReShade add-on) with MinGW-w64, on Linux or in CI.
set -euo pipefail
cd "$(dirname "$0")"
CXX="${CXX:-x86_64-w64-mingw32-g++-posix}"
command -v "$CXX" >/dev/null 2>&1 || CXX=x86_64-w64-mingw32-g++
mkdir -p dist
"$CXX" -std=c++17 -O2 -shared -Wall -Wno-unknown-pragmas -Iinclude -Imingw \
  -DWIN32_LEAN_AND_MEAN -DNOMINMAX -D_WIN32_WINNT=0x0A00 \
  merithud_addon.cpp -o dist/merithud.addon64 \
  -s -static -static-libgcc -static-libstdc++ -lws2_32 -Wl,--subsystem,windows
echo "built $(pwd)/dist/merithud.addon64"
