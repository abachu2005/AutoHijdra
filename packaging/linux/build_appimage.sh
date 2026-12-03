#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DIST="$ROOT/packaging/dist"
BUNDLE="$DIST/AutoHijdra"
APPDIR="$DIST/AutoHijdra.AppDir"
OUT="$DIST/AutoHijdra-linux-x86_64.AppImage"

[[ "$(uname -s)" == "Linux" ]] || {
  echo "Linux is required to build an AppImage" >&2
  exit 1
}

if [[ ! -d "$BUNDLE" ]]; then
  pyinstaller "$ROOT/packaging/autohijdra.spec" --noconfirm --clean \
    --distpath "$DIST" --workpath "$ROOT/packaging/build"
fi

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/applications"
cp -R "$BUNDLE/." "$APPDIR/usr/bin/"

cat > "$APPDIR/autohijdra.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=AutoHijdra
Exec=AppRun
Icon=autohijdra
Categories=Science;MedicalSoftware;
Comment=Physician-in-the-loop research Hijdra scoring
Terminal=false
EOF
cp "$APPDIR/autohijdra.desktop" "$APPDIR/usr/share/applications/"

# appimagetool requires an icon named by the desktop file. This simple,
# dependency-free SVG can be replaced by branded artwork later.
cat > "$APPDIR/autohijdra.svg" <<'EOF'
<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect width="256" height="256" rx="48" fill="#101826"/>
  <circle cx="128" cy="128" r="77" fill="none" stroke="#56c2b6" stroke-width="18"/>
  <path d="M75 128h106M128 75v106" stroke="#eef6f5" stroke-width="18" stroke-linecap="round"/>
</svg>
EOF

cat > "$APPDIR/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/AutoHijdra" "$@"
EOF
chmod +x "$APPDIR/AppRun"

tool="$(command -v appimagetool || true)"
if [[ -z "$tool" ]]; then
  echo "appimagetool is required; install it or set it on PATH" >&2
  exit 1
fi
ARCH=x86_64 "$tool" "$APPDIR" "$OUT"
echo "Built $OUT"
