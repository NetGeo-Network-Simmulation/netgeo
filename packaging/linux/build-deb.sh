#!/usr/bin/env bash
# NetGeo Linux .deb package — wraps the same onedir bundle as the AppImage/
# tarball into a real Debian package: `apt install ./netgeo_*.deb` registers
# it in dpkg, pulls in the Qt/QtWebEngine runtime libs automatically, and
# gives a clean `apt remove netgeo`.
#
# ponytail: dpkg-deb is already present here and on the ubuntu-22.04 CI
# runner — no fpm/nfpm dependency needed for a native build (amd64 or arm64, picked from uname -m).
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." &>/dev/null && pwd)"
BUNDLE_DIR="${1:-$REPO_ROOT/packaging/dist-container/dist/netgeo}"
# Absolute for the same reason as build-rpm.sh: keep both scripts working
# no matter what the caller's cwd is.
BUNDLE_DIR="$(cd -- "$BUNDLE_DIR" &>/dev/null && pwd || echo "$BUNDLE_DIR")"
STAGE="$REPO_ROOT/packaging/linux/deb-build"
OUT_DIR="$REPO_ROOT/packaging"

if [ ! -x "$BUNDLE_DIR/netgeo" ]; then
    echo "error: onedir bundle not found at $BUNDLE_DIR" >&2
    echo "build it first: ./packaging/linux/build-in-container.sh" >&2
    exit 1
fi

VERSION="$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' "$REPO_ROOT/backend/app/core/config.py")"
if [ -z "$VERSION" ]; then
    echo "error: could not read APP_VERSION from backend/app/core/config.py" >&2
    exit 1
fi

case "$(uname -m)" in
    x86_64)  DEB_ARCH=amd64 ;;
    aarch64) DEB_ARCH=arm64 ;;
    *) echo "error: unsupported architecture $(uname -m)" >&2; exit 1 ;;
esac

echo "Building .deb staging tree at $STAGE ..."
rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN" "$STAGE/opt/netgeo" "$STAGE/usr/bin" \
    "$STAGE/usr/share/applications"

# Whole onedir bundle, unmodified (same layout as build-appimage.sh's AppDir).
cp -r "$BUNDLE_DIR"/. "$STAGE/opt/netgeo"/
ln -s /opt/netgeo/netgeo "$STAGE/usr/bin/netgeo"

sed "s|__NETGEO_EXEC__|/opt/netgeo/netgeo|" "$REPO_ROOT/packaging/linux/netgeo.desktop" \
    > "$STAGE/usr/share/applications/netgeo.desktop"

# Headless engine unit (#15), shipped disabled: `systemctl enable --now netgeo`.
install -Dm644 "$REPO_ROOT/packaging/headless/netgeo.service" "$STAGE/usr/lib/systemd/system/netgeo.service"

for size in 128 256 512; do
    dest_dir="$STAGE/usr/share/icons/hicolor/${size}x${size}/apps"
    mkdir -p "$dest_dir"
    cp "$REPO_ROOT/packaging/icons/netgeo-${size}.png" "$dest_dir/netgeo.png"
done

# libxkbfile1..libwayland-server0 (2nd half): the bundled Qt xcb/wayland plugins
# and QtWebEngine need these (libgbm1 comes from the host, see strip-system-libs.sh); a minimal ubuntu:26.10 image lacked them (QA 2026-11-01).
# No t64 `|` alternatives needed: only libasound2/libatspi2.0-0 were renamed on
# 24.04+ and their t64 packages Provide the old names.
#
# Debian/Ubuntu names for the same Qt/QtWebEngine runtime libs listed under
# Fedora names in packaging/linux/rpm/netgeo.spec — see also the
# "Install Qt runtime libs" step in .github/workflows/desktop.yml, which
# installs these same packages to make PyInstaller's own Analysis pass.
#
# libstdc++6 + libx11-6: strip-system-libs.sh (run on the bundle before this
# script) deliberately removes the bundled libstdc++.so.6/libX11.so.6 so the
# app links the system's copies instead (see that script's comment for why).
# Declaring them here is what makes `apt install ./netgeo_*.deb` guarantee
# they exist. libgcc_s.so.1 isn't named directly — its package name has
# changed across Debian/Ubuntu releases (libgcc1 vs libgcc-s1) while
# libstdc++6 has always depended on whichever is current, so pulling it in
# transitively is more stable than guessing a name here.
cat > "$STAGE/DEBIAN/control" <<EOF
Package: netgeo
Version: $VERSION
Section: net
Priority: optional
Architecture: $DEB_ARCH
Depends: libgl1, libegl1, libxkbcommon0, libxcb-cursor0, libnss3, libxcomposite1, libxdamage1, libxrandr2, libxtst6, libasound2, libatspi2.0-0, libstdc++6, libx11-6, libxkbfile1, libxkbcommon-x11-0, libxcb-xkb1, libxcb-shape0, libxcb-keysyms1, libxcb-icccm4, libfreetype6, libfontconfig1, libwayland-cursor0, libpulse0, libxfixes3, libpango-1.0-0, libharfbuzz0b, libcairo2, libwayland-server0, libgbm1
Recommends: passt
Maintainer: NetGeo <noreply@netgeo.invalid>
Homepage: https://github.com/NetGeo-Network-Simmulation/netgeo
Description: Network simulation + GIS/digital-twin platform
 NetGeo simulates IP/routing networks with a GIS/digital-twin overlay for
 physical plant, rack layout, and RF planning.
EOF

# Cache refresh only — dpkg itself removes the files this package owns
# (opt/netgeo, the /usr/bin symlink, desktop entry, icons) on removal; it
# never touches $HOME, so ~/.config/netgeo/ (offline-map.mbtiles) is safe
# without any extra logic here.
cat > "$STAGE/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
[ -d /run/systemd/system ] && systemctl daemon-reload || true
EOF
cp "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/postrm"
# Stop the headless service before its binary goes away (no-op when it was never enabled).
cat > "$STAGE/DEBIAN/prerm" <<'EOF'
#!/bin/sh
[ -d /run/systemd/system ] && systemctl disable --now netgeo.service >/dev/null 2>&1 || true
EOF
chmod 755 "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/postrm" "$STAGE/DEBIAN/prerm"

echo "Packing .deb ..."
OUT_FILE="$OUT_DIR/netgeo_${VERSION}_${DEB_ARCH}.deb"
rm -f "$OUT_FILE"
dpkg-deb -Zxz --root-owner-group --build "$STAGE" "$OUT_FILE"

echo "Built: $OUT_FILE ($(du -h "$OUT_FILE" | cut -f1))"
