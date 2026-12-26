#!/usr/bin/env bash
# Release-notes header for the desktop installers: an install table built from
# the files that actually exist in <dir> (a best-effort leg that failed, e.g.
# Windows arm64, shows up as "not in this release" instead of a dead link).
# usage: gen-release-notes.sh <dir> <version>      (markdown on stdout)
set -euo pipefail

DIR="${1:?usage: gen-release-notes.sh <dir> <version>}"
V="${2:?usage: gen-release-notes.sh <dir> <version>}"

row() { # os arch ext "install command"
    local f="netgeo_${V}_$1_$2.$3"
    if [ -f "$DIR/$f" ]; then
        printf '| %s | %s | `%s` | %s |\n' "$1" "$2" "$f" "${4//FILE/$f}"
    else
        printf '| %s | %s | `%s` | not in this release (its build leg failed) |\n' "$1" "$2" "$f"
    fi
}

cat <<HDR
## Install

| OS | CPU | File | How |
|----|-----|------|-----|
HDR
for a in amd64 arm64; do
    row linux "$a" deb 'Debian/Ubuntu: `sudo apt install ./FILE`'
    row linux "$a" rpm 'Fedora/RHEL: `sudo dnf install ./FILE`'
    row linux "$a" AppImage '`chmod +x FILE && ./FILE`'
    row linux "$a" tar.gz 'unpack, run `linux/install.sh`'
done
for a in amd64 arm64; do
    row windows "$a" exe 'run the installer (per-user, no admin); if SmartScreen asks: More info > Run anyway'
done
for a in arm64 amd64; do
    row macos "$a" dmg 'drag NetGeo to Applications; first launch: right-click > Open'
done

cat <<FTR

Verify: \`sha256sum -c SHA256SUMS\` (macOS: \`shasum -a 256 -c SHA256SUMS\`). \`SHA256SUMS.asc\` is added by the maintainer after release.

**Platform floors**
- Linux amd64: glibc 2.35+ (built on Ubuntu 22.04). Linux arm64: glibc 2.39+ (built on Ubuntu 24.04, the oldest image whose PySide6 arm64 wheel installs), i.e. Ubuntu 24.04+, Debian 13+, Fedora 40+.
- Windows arm64 is best-effort: the PySide6/QtWebEngine and native-extension wheels for win-arm64 are incomplete, so the leg may be absent; the x64 installer also runs on Windows on Arm through emulation.
- macOS: arm64 (Apple Silicon) and Intel .dmg are ad-hoc signed, not notarized. Gatekeeper blocks the first launch: right-click the app > Open, or run \`xattr -dr com.apple.quarantine /Applications/NetGeo.app\`.
- The Windows x64/arm64 installer is Authenticode-signed only when SignPath is configured; check the file's Digital Signatures tab.
FTR
