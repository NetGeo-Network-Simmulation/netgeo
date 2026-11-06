#!/usr/bin/env bash
# NetGeo macOS .dmg — run on macOS. Order: icns -> PyInstaller (BUNDLE ->
# NetGeo.app, see netgeo.spec) -> ad-hoc codesign -> hdiutil dmg.
# usage: build-dmg.sh <outdir>   (needs the frontend built + deps installed)
# Unsigned/un-notarized by design: users right-click > Open the first time
# (Gatekeeper), see packaging/README.md. Ad-hoc `codesign -s -` is what lets
# arm64 binaries run at all.
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." &>/dev/null && pwd)"
OUT="${1:?usage: build-dmg.sh <outdir>}"
mkdir -p "$OUT"
OUT="$(cd -- "$OUT" && pwd)"
VERSION="$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' "$REPO_ROOT/backend/app/core/config.py")"
[ -n "$VERSION" ] || { echo "error: APP_VERSION not found" >&2; exit 1; }
case "$(uname -m)" in
    arm64)  A=arm64 ;;
    x86_64) A=amd64 ;;
    *) echo "error: unsupported architecture $(uname -m)" >&2; exit 1 ;;
esac

# icns from the PNGs we ship (no 1024px source, so no 512@2x slot)
ICONSET="$(mktemp -d)/netgeo.iconset"
mkdir -p "$ICONSET"
ICONS="$REPO_ROOT/packaging/icons"
cp "$ICONS/netgeo-16.png"  "$ICONSET/icon_16x16.png"
cp "$ICONS/netgeo-32.png"  "$ICONSET/icon_16x16@2x.png"
cp "$ICONS/netgeo-32.png"  "$ICONSET/icon_32x32.png"
cp "$ICONS/netgeo-64.png"  "$ICONSET/icon_32x32@2x.png"
cp "$ICONS/netgeo-128.png" "$ICONSET/icon_128x128.png"
cp "$ICONS/netgeo-256.png" "$ICONSET/icon_128x128@2x.png"
cp "$ICONS/netgeo-256.png" "$ICONSET/icon_256x256.png"
cp "$ICONS/netgeo-512.png" "$ICONSET/icon_256x256@2x.png"
cp "$ICONS/netgeo-512.png" "$ICONSET/icon_512x512.png"
iconutil -c icns "$ICONSET" -o "$REPO_ROOT/packaging/macos/netgeo.icns"

cd "$REPO_ROOT/packaging"
pyinstaller netgeo.spec --distpath ./dist --workpath ./build --noconfirm

APP="$REPO_ROOT/packaging/dist/NetGeo.app"
[ -d "$APP" ] || { echo "error: PyInstaller did not produce $APP" >&2; exit 1; }
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/NetGeo.app"
ln -s /Applications "$STAGE/Applications"
DMG="$OUT/netgeo_${VERSION}_macos_${A}.dmg"
rm -f "$DMG"
hdiutil create -volname "NetGeo $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
echo "Built: $DMG ($(du -h "$DMG" | cut -f1))"
