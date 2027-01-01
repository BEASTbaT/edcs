#!/usr/bin/env bash
# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
# Build a standalone Windows .exe from Linux using Wine + Windows Python + PyInstaller.
#
# Output: dist/EDCS-windows-x64.exe (single file, no Python needed on the target PC)
#
# Uses its own Wine prefix (default ~/.cache/colonization-finder-wine) so your
# regular ~/.wine is left alone. First run downloads and installs Windows
# Python; later runs reuse it and only rebuild.

set -euo pipefail

PY_VERSION="${PY_VERSION:-3.12.10}"
APP_NAME="EDCS"
ASSET="EDCS-windows-x64.exe"
HERE="$(cd "$(dirname "$0")/.." && pwd)"   # the repo

export WINEPREFIX="${WINEPREFIX:-$HOME/.cache/colonization-finder-wine}"
export WINEARCH=win64
export WINEDEBUG=-all

PY_DIR_WIN='C:\Python'
PY_EXE="$WINEPREFIX/drive_c/Python/python.exe"

if [[ ! -f "$PY_EXE" ]]; then
    echo ">> Creating Wine prefix at $WINEPREFIX"
    wineboot --init >/dev/null 2>&1
    wineserver -w

    installer="$WINEPREFIX/python-$PY_VERSION-amd64.exe"
    if [[ ! -f "$installer" ]]; then
        echo ">> Downloading Windows Python $PY_VERSION"
        curl -fL --retry 3 -o "$installer" \
            "https://www.python.org/ftp/python/$PY_VERSION/python-$PY_VERSION-amd64.exe"
    fi

    echo ">> Installing Windows Python into the prefix"
    wine "$installer" /quiet InstallAllUsers=0 TargetDir="$PY_DIR_WIN" \
        Include_test=0 Include_doc=0 Include_launcher=0 Include_tcltk=1 \
        PrependPath=0 Shortcuts=0
    wineserver -w

    [[ -f "$PY_EXE" ]] || { echo "!! Python install failed ($PY_EXE missing)"; exit 1; }
fi

echo ">> Installing build dependencies"
wine "$PY_EXE" -m pip install --disable-pip-version-check -q --upgrade pip
wine "$PY_EXE" -m pip install --disable-pip-version-check -q --upgrade pyinstaller requests

echo ">> Building $ASSET"
cd "$HERE"
rm -rf build/windows "dist/$ASSET"
python3 tools/make_version_info.py build/windows/version_info.txt
# Run with the Windows Python so the licences match what gets bundled.
wine "$PY_EXE" tools/make_notices.py build/windows/THIRD-PARTY-LICENSES.txt
wine "$PY_EXE" -m PyInstaller --noconfirm --clean --onefile --windowed --noupx \
    --version-file build/windows/version_info.txt \
    --add-data "LICENSE:." --add-data "NOTICE:." \
    --add-data "build/windows/THIRD-PARTY-LICENSES.txt:." \
    --name "$APP_NAME" --icon assets/edcs.ico --add-data "assets:assets" \
    --workpath build/windows src/app.py
wineserver -w
rm -f "$APP_NAME.spec"
mv "dist/$APP_NAME.exe" "dist/$ASSET"

echo
echo ">> Done: $HERE/dist/$ASSET"
ls -lh "dist/$ASSET"
