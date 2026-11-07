#!/usr/bin/env bash
# Removes bundled runtime libs whose ABI MUST match the host's mesa/GL
# driver and X11 stack, not the CI build host's.
#
# Root cause (proven, not re-diagnosed here): PyInstaller's Analysis
# follows PySide6/QtWebEngine's own .so dependencies (ldd) and copies
# libstdc++.so.6 + libgcc_s.so.1 + libX11.so.6 from the build host
# (ubuntu-22.04, GLIBCXX_3.4.30) straight into the onedir bundle. On a
# newer host (Fedora 44, GLIBCXX_3.4.36) Qt's platform plugin loads the
# BUNDLED old libstdc++/libgcc_s into the same process as the system mesa
# driver, which needs newer GLIBCXX symbols -> driver load fails -> Wayland
# "EGL not available", X11 "Could not initialize GLX" then crash. Deleting
# the bundled copies (host's dynamic linker then falls through to
# /usr/lib) was verified to produce a working native window with zero
# EGL/GLX errors.
#
# libX11.so.6 gets the same treatment: it's loaded into the same process
# as the system GLX/Xorg stack (Qt's xcb platform plugin + mesa's DRI
# loader), so a stale bundled copy is the same class of risk. libexpat.so.1
# is NOT touched here — it's pulled in for XML parsing, never dlopen'd
# alongside the GL driver, so there is no shared-ABI hazard to fix.
#
# libgbm.so.1 (same class, found 2026-11-01 on Ubuntu 26.10 / Mesa 26.2): the
# bundled ubuntu-22.04 libgbm loads the host's iris_dri.so but fails the DRI
# loader handshake ("did not find extension DRI_Mesa version 1" / "failed to
# bind extensions"), so gbm_create_device() returns NULL, Chromium's GPU
# process loses EGL, WebGL drops to SwiftShader on the CPU and the Qt window
# goes "not responding". The host libgbm (Mesa's own, matched to its DRI
# drivers) works. libgbm is dlopen-coupled to the driver set exactly like
# libstdc++ above, so it is never bundled: .deb/.rpm declare libgbm1 /
# mesa-libgbm.
#
# libxkbcommon.so.0 / libxkbcommon-x11.so.0 (found 2026-11-07, SIGSEGV on window
# close): the bundled ubuntu-22.04 libxkbcommon frees xkb_keymap/xkb_state objects
# that the HOST libxkbcommon-x11 (1.13) created, so the struct layouts disagree
# and xkb_keymap_unref crashes during QXcbConnection teardown. Both xkb libs
# must come from one place -> neither is bundled; .deb/.rpm declare
# libxkbcommon0 + libxkbcommon-x11-0 / libxkbcommon + libxkbcommon-x11. AppImage
# and tarball rely on the host (any X11/Wayland desktop ships them).
#
# Runs on the onedir bundle BEFORE it is wrapped into AppImage/.deb/.rpm/
# tarball (all four copy this same directory verbatim) — one strip here
# fixes all of them. .deb/.rpm declare Depends/Requires on the distro's
# libstdc++/libX11/libgbm packages (see build-deb.sh, rpm/netgeo.spec) so
# apt/dnf guarantee they exist; libgcc_s rides along as libstdc++'s own
# transitive dependency, so it isn't declared by name (that package name
# has changed across distro releases — libgcc1 vs libgcc-s1 — declaring
# libstdc++ is the stable way to pull in whichever is current).
#
# AppImage and the plain tarball have NO package manager: with these libs
# no longer bundled, both now require the host to already provide them.
# For libstdc++/libgcc_s/libX11 that's a safe bet — practically every
# Linux desktop ships them (X11 or XWayland, plus any C++ program at all)
# — but it is a real, new requirement, written down here rather than left
# implicit.
set -euo pipefail

BUNDLE_DIR="${1:?usage: strip-system-libs.sh <onedir bundle dir>}"
LIBDIR="$BUNDLE_DIR/_internal"
[ -d "$LIBDIR" ] || LIBDIR="$BUNDLE_DIR"  # older PyInstaller: flat layout

for lib in libstdc++.so.6 libgcc_s.so.1 libX11.so.6 libgbm.so.1 "$LIBDIR"/libxkbcommon*.so*; do
    lib="${lib##*/}"
    if [ -e "$LIBDIR/$lib" ]; then
        rm -f "$LIBDIR/$lib"
        echo "strip-system-libs: removed bundled $lib (must match system driver ABI)"
    fi
done
