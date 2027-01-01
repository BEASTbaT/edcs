#!/usr/bin/env bash
# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
# Build a Linux AppImage with PyInstaller + appimagetool.
#
# Output: dist/EDCS-linux-x86_64.AppImage (single file; chmod +x and run).
#
# PyInstaller bundles Python, Tk and the app into a folder; appimagetool
# wraps that folder into one executable. Build on the oldest distro you want
# to support: the AppImage needs a glibc at least as new as the build
# machine's, which is why the release workflow uses Ubuntu 22.04.
#
#   PYTHON=python3.12 ./tools/build_appimage.sh    # pick the interpreter

set -euo pipefail

APP_NAME="EDCS"
ASSET="EDCS-linux-x86_64.AppImage"
HERE="$(cd "$(dirname "$0")/.." && pwd)"   # the repo
PYTHON="${PYTHON:-python3}"
BUILD="$HERE/build/appimage"
TOOL="$HERE/build/appimagetool-x86_64.AppImage"

cd "$HERE"
"$PYTHON" -c "import tkinter" || { echo "!! $PYTHON has no tkinter"; exit 1; }

echo ">> Preparing build environment"
rm -rf "$BUILD"
mkdir -p "$BUILD" dist
"$PYTHON" -m venv "$BUILD/venv"
"$BUILD/venv/bin/python" -m pip install --disable-pip-version-check -q --upgrade pip
"$BUILD/venv/bin/python" -m pip install --disable-pip-version-check -q pyinstaller requests

echo ">> Collecting licences"
"$BUILD/venv/bin/python" tools/make_notices.py "$BUILD/THIRD-PARTY-LICENSES.txt"

echo ">> Bundling with PyInstaller"
"$BUILD/venv/bin/python" -m PyInstaller --noconfirm --clean --onedir --windowed \
    --name "$APP_NAME" --add-data "$HERE/assets:assets" \
    --add-data "$HERE/LICENSE:." --add-data "$HERE/NOTICE:." \
    --add-data "$BUILD/THIRD-PARTY-LICENSES.txt:." \
    --distpath "$BUILD/dist" --workpath "$BUILD/work" --specpath "$BUILD" \
    src/app.py

echo ">> Assembling AppDir"
APPDIR="$BUILD/AppDir"
mkdir -p "$APPDIR/usr/lib"
cp -a "$BUILD/dist/$APP_NAME" "$APPDIR/usr/lib/edcs"
cp assets/edcs.png "$APPDIR/edcs.png"
cp assets/edcs.png "$APPDIR/.DirIcon"
cat > "$APPDIR/edcs.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=EDCS
GenericName=Elite Dangerous Colonization Scout
Comment=Find and plan Elite Dangerous colony claims
Exec=EDCS
Icon=edcs
Categories=Game;Utility;
Terminal=false
DESKTOP
cat > "$APPDIR/AppRun" <<'APPRUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/edcs/EDCS" "$@"
APPRUN
chmod +x "$APPDIR/AppRun"

if [[ ! -x "$TOOL" ]]; then
    echo ">> Downloading appimagetool"
    curl -fL --retry 3 -o "$TOOL" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
    chmod +x "$TOOL"
fi

echo ">> Packing AppImage"
# Extract-and-run: appimagetool is itself an AppImage and would otherwise
# need FUSE, which CI runners and containers often lack.
APPIMAGE_EXTRACT_AND_RUN=1 ARCH=x86_64 "$TOOL" --no-appstream "$APPDIR" "dist/$ASSET"

echo
echo ">> Done: $HERE/dist/$ASSET"
ls -lh "dist/$ASSET"
