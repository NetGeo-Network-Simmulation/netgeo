#!/bin/sh
# Convert a VyOS rolling ISO that YOU downloaded into the local image NetGeo's
# `vyos` kind runs: localhost/netgeo/vyos:rolling. Nothing is downloaded here.
#
#   packaging/nos/vyos/build.sh /path/to/vyos-rolling-amd64.iso [/path/to/vyos-build/scripts/iso-to-oci]
#
# Steps follow docs.vyos.io/en/1.5/installation/virtual/docker.html ("Option B:
# build the image from a downloaded ISO"): `iso-to-oci <iso>` from the public
# vyos-build repo (you clone it yourself), then `import ... CMD ["/sbin/init"]`.
# The docs call it with docker; podman import takes the same --change syntax.
# UNVERIFIED: not run here (no podman, no ISO on the authoring host).
set -eu

ISO=${1:?usage: build.sh <vyos-rolling.iso> [path/to/vyos-build/scripts/iso-to-oci]}
ISO_TO_OCI=${2:-./vyos-build/scripts/iso-to-oci}
TAG=localhost/netgeo/vyos:rolling   # must match engine/emulation/kinds.py

[ -f "$ISO" ] || { echo "ISO not found: $ISO" >&2; exit 1; }
[ -x "$ISO_TO_OCI" ] || { echo "iso-to-oci not found or not executable: $ISO_TO_OCI (git clone the public vyos-build repo, see README)" >&2; exit 1; }
command -v podman >/dev/null || { echo "podman is required" >&2; exit 1; }

ISO=$(cd "$(dirname "$ISO")" && pwd)/$(basename "$ISO")
ISO_TO_OCI=$(cd "$(dirname "$ISO_TO_OCI")" && pwd)/$(basename "$ISO_TO_OCI")
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# iso-to-oci writes vyos-<version>-oci-<arch>.tar.xz into the current directory
# (needs xorriso, squashfs-tools, jq, tar, xz-utils on PATH).
(cd "$WORK" && "$ISO_TO_OCI" "$ISO")
TARBALL=$(ls "$WORK"/vyos-*-oci-*.tar.xz)

podman import --change 'CMD ["/sbin/init"]' "$TARBALL" "$TAG"
echo "built $TAG"
