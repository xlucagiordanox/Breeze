#!/bin/sh
# Build the Breeze .deb package for Debian (architecture: all).
#
# Usage: scripts/build_deb.sh [version]
# Output: breeze_<version>_all.deb in the project root.
#
# The package installs the breeze Python package into the system
# site-packages, a /usr/bin/breeze launcher and a .desktop entry.
# Dependencies (python3-gi, GTK4, VTE) are declared in DEBIAN/control.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
VERSION=${1:-$(grep -m1 'set_version' "$ROOT/breeze/app.py" | sed 's/.*"\(.*\)".*/\1/')}
PYVER=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
BUILD=/tmp/breeze-deb-build
OUT="$ROOT/breeze_${VERSION}_all.deb"

rm -rf "$BUILD"
mkdir -p "$BUILD/DEBIAN" "$BUILD/usr/lib/python$PYVER/site-packages" \
         "$BUILD/usr/bin" "$BUILD/usr/share/applications" \
         "$BUILD/usr/share/doc/breeze"

# Python package (no bytecode caches).
cp -r "$ROOT/breeze" "$BUILD/usr/lib/python$PYVER/site-packages/breeze"
find "$BUILD/usr/lib" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true

# Launcher.
printf '#!/bin/sh\nexec python3 -m breeze "$@"\n' > "$BUILD/usr/bin/breeze"
chmod 755 "$BUILD/usr/bin/breeze"

# Desktop entry.
cat > "$BUILD/usr/share/applications/breeze.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Breeze
Comment=Lightweight Linux terminal with tabs, themes and transparency
Exec=breeze
Icon=breeze
Terminal=false
Categories=System;TerminalEmulator;
EOF

# Docs + control file.
cp "$ROOT/README.md" "$ROOT/LICENSE" "$BUILD/usr/share/doc/breeze/"
cp -r "$ROOT/docs" "$BUILD/usr/share/doc/breeze/docs"
cp "$ROOT/debian/DEBIAN/control" "$BUILD/DEBIAN/control"
sed -i "s/^Version: .*/Version: $VERSION/" "$BUILD/DEBIAN/control"

# App icon: PNG sizes -> hicolor icon theme (breeze.png per size dir).
for sz in 16 24 32 48 64 128 256 512; do
    mkdir -p "$BUILD/usr/share/icons/hicolor/${sz}x${sz}/apps"
    cp "$ROOT/breeze/data/icons/breeze-${sz}.png" \
       "$BUILD/usr/share/icons/hicolor/${sz}x${sz}/apps/breeze.png"
done

rm -f "$OUT"
dpkg-deb --build --root-owner-group "$BUILD" "$OUT"
echo "Built: $OUT"