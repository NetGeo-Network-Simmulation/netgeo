#!/usr/bin/env bash
# NetGeo Linux AppImage — wraps the glibc-2.35-floor onedir bundle
# (packaging/linux/build-in-container.sh) into a single-file AppImage.
#
# WebKitGTK is NOT bundled (see docs/qa/2026-08-30-format-installer-linux.md
# §F: GObject-Introspection typelibs are data files resolved from system
# paths at runtime, not Python imports, and PyInstaller has no hook that
# collects them). It stays a documented system prerequisite. The native
# window's real backend since the Qt slice is PySide6/QtWebEngine instead —
# that IS fully bundled: netgeo.spec's hiddenimports pull in PyInstaller's
# own hook-PySide6.QtWebEngineCore.py, which copies the QtWebEngineProcess
# helper binary + Qt resources straight into the onedir bundle this script
# packages, so nothing extra is needed here. launcher.py still falls back to
# the system browser (with the GTK install hint) if even that fails.
#
# ponytail: the onedir bundle is already self-contained (its own glibc-
# pinned .so files) — we don't need linuxdeploy's dependency-chasing
# (--executable) on top of it, that would just risk overwriting bundled
# libs with mismatched system ones. AppDir is hand-built; linuxdeploy-
# plugin-appimage only squashes it (that's its whole job — see its own
# docs, it doesn't deploy dependencies itself, `linuxdeploy` core does).
#
# strip-system-libs.sh (run on $BUNDLE_DIR upstream, in CI / build-in-
# container.sh) removes bundled libstdc++.so.6/libgcc_s.so.1/libX11.so.6
# so they can't fight the host's mesa driver ABI (FIX-GLIBCXX). This
# AppImage has NO package manager to declare a dependency with, unlike the
# .deb/.rpm — it now requires the host to already provide those libs. That
# is a safe bet (every C++ program needs libstdc++/libgcc_s; libX11 covers
# both native X11 and XWayland-on-Wayland) but is a real new requirement,
# stated here rather than left implicit.
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." &>/dev/null && pwd)"
BUNDLE_DIR="${1:-$REPO_ROOT/packaging/dist-container/dist/netgeo}"
TOOLS_DIR="${APPIMAGE_TOOLS_DIR:-$REPO_ROOT/packaging/linux/.appimage-tools}"
OUT_DIR="$REPO_ROOT/packaging"
APPDIR="$REPO_ROOT/packaging/linux/AppDir"

if [ ! -x "$BUNDLE_DIR/netgeo" ]; then
    echo "error: onedir bundle not found at $BUNDLE_DIR" >&2
    echo "build it first: ./packaging/linux/build-in-container.sh" >&2
    exit 1
fi

# Native build only (CI uses an arm64 runner for aarch64): tool + AppImage arch follow the host.
ARCH="$(uname -m)"
case "$ARCH" in
    x86_64)  LD_SHA=c20cd71e3a4e3b80c3483cef793cda3f4e990aca14014d23c544ca3ce1270b4d
             PL_SHA=992d502a248e14ab185448ddf6f6e7d25558cb84d4623c354c3af350c25fccb3 ;;
    aarch64) LD_SHA=620095110d693282b8ebeb244a95b5e911cf8f65f76c88b4b47d16ae6346fcff
             PL_SHA=83c292149274965a865dcd44c135cfca8ba28c6b7de3eb628d4b8b5f248af17c ;;
    *) echo "error: unsupported architecture $ARCH" >&2; exit 1 ;;
esac

mkdir -p "$TOOLS_DIR"
LINUXDEPLOY="$TOOLS_DIR/linuxdeploy-$ARCH.AppImage"
PLUGIN="$TOOLS_DIR/linuxdeploy-plugin-appimage-$ARCH.AppImage"
# ponytail: pinned dated release tags, not "continuous" (a rolling tag —
# the file behind it changes over time, so a rebuild months later would
# silently pack a different linuxdeploy/appimagetool). Bump these two
# tags deliberately when a newer one is needed.
# These binaries are EXECUTED during the build, so each is also pinned by
# SHA-256 (a re-pushed release asset or a hijacked CDN must fail the build, not
# get packed into the shipped AppImage). Bump URL and hash together.
for triple in \
    "$LINUXDEPLOY $LD_SHA https://github.com/linuxdeploy/linuxdeploy/releases/download/1-alpha-20251107-1/linuxdeploy-$ARCH.AppImage" \
    "$PLUGIN $PL_SHA https://github.com/linuxdeploy/linuxdeploy-plugin-appimage/releases/download/1-alpha-20250213-1/linuxdeploy-plugin-appimage-$ARCH.AppImage"
do
    read -r dest sha url <<<"$triple"
    if [ ! -f "$dest" ]; then
        echo "Fetching $(basename "$dest") ..."
        # -f: fail (non-zero exit) on HTTP errors instead of writing the
        # error page body to $dest and reporting success — that was a
        # silent-corruption bug, not just a missing retry.
        curl -fL -o "$dest" -s "$url"
    fi
    if ! echo "$sha  $dest" | sha256sum -c --status -; then
        echo "error: SHA-256 mismatch for $(basename "$dest") (expected $sha)" >&2
        rm -f "$dest"
        exit 1
    fi
    chmod +x "$dest"
done

# --appimage-extract-and-run: this environment has no guarantee of a FUSE
# mount available (rootless, no sudo) — extract-and-run sidesteps that
# instead of failing outright.
RUN_FLAG="--appimage-extract-and-run"

echo "Building AppDir at $APPDIR ..."
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/icons/hicolor/256x256/apps"

# Whole onedir bundle, unmodified — the "netgeo" executable expects its
# sibling support files (_internal/ or flat .so/.pyz, PyInstaller-version-
# dependent) to sit right next to it.
cp -r "$BUNDLE_DIR" "$APPDIR/usr/bin/netgeo-bundle"

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/netgeo-bundle/netgeo" "$@"
EOF
chmod +x "$APPDIR/AppRun"

sed "s|__NETGEO_EXEC__|AppRun|" "$REPO_ROOT/packaging/linux/netgeo.desktop" \
    > "$APPDIR/usr/share/applications/netgeo.desktop"
cp "$APPDIR/usr/share/applications/netgeo.desktop" "$APPDIR/netgeo.desktop"
cp "$REPO_ROOT/packaging/icons/netgeo-256.png" \
    "$APPDIR/usr/share/icons/hicolor/256x256/apps/netgeo.png"
cp "$REPO_ROOT/packaging/icons/netgeo-256.png" "$APPDIR/netgeo.png"

echo "Packing AppImage ..."
cd "$OUT_DIR"
rm -f "NetGeo-$ARCH.AppImage"
ARCH="$ARCH" "$PLUGIN" $RUN_FLAG --appdir "$APPDIR"
mv ./*-"$ARCH".AppImage "NetGeo-$ARCH.AppImage" 2>/dev/null || true

echo "Built: $OUT_DIR/NetGeo-$ARCH.AppImage ($(du -h "$OUT_DIR/NetGeo-$ARCH.AppImage" | cut -f1))"
