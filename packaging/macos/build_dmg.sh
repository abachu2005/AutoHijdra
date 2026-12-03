#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DIST="$ROOT/packaging/dist"
APP="$DIST/AutoHijdra.app"
DMG="$DIST/AutoHijdra.dmg"

[[ "$(uname -s)" == "Darwin" ]] || {
  echo "macOS is required to build a DMG" >&2
  exit 1
}

if [[ ! -d "$APP" ]]; then
  pyinstaller "$ROOT/packaging/autohijdra.spec" --noconfirm --clean \
    --distpath "$DIST" --workpath "$ROOT/packaging/build"
fi

rm -f "$DMG"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
cp -R "$APP" "$stage/"
ln -s /Applications "$stage/Applications"
if command -v create-dmg >/dev/null 2>&1; then
  create-dmg \
    --volname "AutoHijdra" \
    --window-size 640 400 \
    --icon-size 110 \
    --icon "AutoHijdra.app" 160 200 \
    --app-drop-link 480 200 \
    --no-internet-enable \
    "$DMG" "$stage"
else
  hdiutil create -volname "AutoHijdra" -srcfolder "$stage" -ov -format UDZO "$DMG"
fi

echo "Built $DMG"
