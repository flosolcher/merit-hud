#!/usr/bin/env bash
# Build a standalone Linux binary (dist/merithud) with PyInstaller.
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv .build-venv
# shellcheck disable=SC1091
. .build-venv/bin/activate
pip install --quiet --upgrade pip pyinstaller PySide6
python merithud.py --write-icon build/icon.png
pyinstaller --noconfirm --onefile --windowed --name merithud \
  --icon build/icon.png merithud.py
echo "built: dist/merithud"
