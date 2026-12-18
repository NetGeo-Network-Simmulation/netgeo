# NetGeo .rpm — repackages the PyInstaller onedir bundle, does not compile
# anything. Paths come in via `rpmbuild --define` (see build-rpm.sh):
#   _app_version, _bundle_dir, _desktop_file, _icons_dir
#
# ponytail: no %prep/%build, no Source0 tarball — %install copies straight
# from the already-built bundle path. Debuginfo/strip/auto-deps are
# disabled because /opt/netgeo ships PyInstaller's own pinned .so files;
# rpm's default post-build policy (strip binaries, scan for Requires: via
# ldd) would either corrupt them or invent bogus system dependencies.
%global debug_package %{nil}
%global __os_install_post %{nil}
%global __requires_exclude_from ^/opt/netgeo/.*$
%global __provides_exclude_from ^/opt/netgeo/.*$

Name: netgeo
Version: %{_app_version}
Release: 1%{?dist}
Summary: Network simulation + GIS/digital-twin platform
License: Apache-2.0
URL: https://github.com/NetGeo-Network-Simmulation/netgeo
# no BuildArch: the bundle holds native .so files, so rpmbuild stamps the host arch (x86_64 / aarch64)
# Fedora/RHEL names for the same Qt/QtWebEngine runtime libs apt installs
# under Debian/Ubuntu names in .github/workflows/desktop.yml.
#
# libstdc++ + libX11: strip-system-libs.sh (run on the bundle before this
# is packaged) deliberately removes the bundled libstdc++.so.6/libX11.so.6
# so the app links the system's copies instead — see that script for why.
# Declaring them here is what makes `dnf install ./netgeo-*.rpm` guarantee
# they exist. libgcc_s.so.1 isn't named directly: libstdc++ already
# requires the matching libgcc, so it rides along transitively.
Requires: mesa-libGL, mesa-libEGL, libxkbcommon, libxkbcommon-x11, xcb-util-cursor, nss, libXcomposite, libXdamage, libXrandr, libXtst, alsa-lib, at-spi2-core, libstdc++, libX11, mesa-libgbm
# passt carries the cloud node's NAT uplink (bundled netgeo-wire); the rest of NetGeo runs without it.
Recommends: passt

%description
NetGeo simulates IP/routing networks with a GIS/digital-twin overlay for
physical plant, rack layout, and RF planning.

%install
rm -rf %{buildroot}
mkdir -p %{buildroot}/opt/netgeo
cp -r %{_bundle_dir}/. %{buildroot}/opt/netgeo/
mkdir -p %{buildroot}/usr/bin
ln -s /opt/netgeo/netgeo %{buildroot}/usr/bin/netgeo
mkdir -p %{buildroot}/usr/share/applications
install -m644 %{_desktop_file} %{buildroot}/usr/share/applications/netgeo.desktop
for size in 128 256 512; do
    mkdir -p %{buildroot}/usr/share/icons/hicolor/${size}x${size}/apps
    install -m644 %{_icons_dir}/netgeo-${size}.png %{buildroot}/usr/share/icons/hicolor/${size}x${size}/apps/netgeo.png
done

install -Dm644 %{_unit_file} %{buildroot}/usr/lib/systemd/system/netgeo.service

%files
/opt/netgeo
/usr/lib/systemd/system/netgeo.service
/usr/bin/netgeo
/usr/share/applications/netgeo.desktop
/usr/share/icons/hicolor/*/apps/netgeo.png

%post
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications || :
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || :

command -v systemctl >/dev/null 2>&1 && systemctl daemon-reload || :

%preun
# Erase only (not upgrade): stop the headless service before its binary goes away.
[ "$1" -eq 0 ] && command -v systemctl >/dev/null 2>&1 && systemctl disable --now netgeo.service >/dev/null 2>&1 || :

%postun
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications || :
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || :
