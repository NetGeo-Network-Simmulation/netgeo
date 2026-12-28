#!/usr/bin/env bash
# Collect the Linux outputs of build-deb.sh / build-rpm.sh / build-appimage.sh
# plus an install-ready tarball into <outdir> under the release naming scheme
# netgeo_<version>_linux_<amd64|arm64>.<ext>. Native arch only (uname -m).
# usage: stage-release.sh <outdir> [bundle dir, default packaging/dist/netgeo]
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." &>/dev/null && pwd)"
OUT="${1:?usage: stage-release.sh <outdir> [bundle dir]}"
BUNDLE_DIR="${2:-$REPO_ROOT/packaging/dist/netgeo}"
PKG="$REPO_ROOT/packaging"

VERSION="$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' "$REPO_ROOT/backend/app/core/config.py")"
[ -n "$VERSION" ] || { echo "error: APP_VERSION not found" >&2; exit 1; }
M="$(uname -m)"
case "$M" in
    x86_64)  A=amd64; DEB_A=amd64; RPM_A=x86_64 ;;
    aarch64) A=arm64; DEB_A=arm64; RPM_A=aarch64 ;;
    *) echo "error: unsupported architecture $M" >&2; exit 1 ;;
esac

mkdir -p "$OUT"
BASE="netgeo_${VERSION}_linux_${A}"
cp "$PKG/netgeo_${VERSION}_${DEB_A}.deb" "$OUT/$BASE.deb"
cp "$PKG/netgeo-${VERSION}-1.${RPM_A}.rpm" "$OUT/$BASE.rpm"
cp "$PKG/NetGeo-${M}.AppImage" "$OUT/$BASE.AppImage"

T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/netgeo"
cp -r "$BUNDLE_DIR" "$T/netgeo/netgeo"
# build dirs are siblings of the sources by now — leave them out of the tarball
tar -C "$PKG" --exclude=AppDir --exclude=.appimage-tools --exclude=deb-build --exclude=rpm-build -cf - linux | tar -C "$T/netgeo" -xf -
cp -r "$PKG/icons" "$T/netgeo/icons"
XZ_OPT="-6 -T0" tar -C "$T" -cJf "$OUT/$BASE.tar.xz" netgeo
ls -l "$OUT"
