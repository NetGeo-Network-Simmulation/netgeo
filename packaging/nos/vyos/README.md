# Local VyOS image

An emulated router for NetGeo's `vyos` kind (VyOS 1.5 CLI, `set`-style config). **You build it yourself from an ISO you download yourself.**

## What NetGeo does and does not do

- NetGeo **never downloads, bundles, pulls or republishes** VyOS. There is no VyOS image or ISO in this repository, in any installer, or in any release asset. Redistribution rights for the binary image are unverified, so the kind is `bundlable=False`.
- The kind runs only the local image `localhost/netgeo/vyos:rolling`. Without it, a lab containing a `vyos` node is refused with "unsupported: local image is not built" and points here.

## Which ISO

Download the **rolling** ISO yourself from the official VyOS site (docs.vyos.io, Installation page: "Everyone can download bleeding-edge VyOS rolling images"; nightly builds are listed on vyos.net). **LTS images are restricted** to subscribers, contributors, non-profits, emergency services and academic institutions; if you are entitled to one, that is between you and VyOS, and NetGeo does not handle it. Rolling is a moving target: a lab that works on one nightly may need template changes on the next.

## Build

Needs `podman`, `xorriso`, `squashfs-tools`, `jq`, `tar`, `xz-utils`, and a clone of the public vyos-build repository (it contains `scripts/iso-to-oci`):

```
git clone https://github.com/vyos/vyos-build.git
packaging/nos/vyos/build.sh ~/Downloads/vyos-rolling-amd64.iso ./vyos-build/scripts/iso-to-oci
```

`build.sh` runs `iso-to-oci` (extracts the ISO's `live/filesystem.squashfs` into a root-filesystem tarball) and imports it with `CMD ["/sbin/init"]`, the steps in VyOS's own "Deploying a container from ISO" docs (docs.vyos.io 1.5, Installation > Virtual > Docker). Then restart the lab; if it was started before the image existed, call `POST /api/lab/{project_id}/rebuild`.

## How NetGeo drives it

- **Runtime flags:** `privileged` plus `/lib/modules` bind-mounted read-only, as the VyOS docs run it. In rootless podman, privileged is bounded by your user namespace, not the host. The container runs systemd (`/sbin/init`) and takes a while to boot; NetGeo waits up to the kind's boot timeout.
- **Config push:** the generated `vyos.j2` text (only `set` / `delete` lines are accepted; shell metacharacters are refused) is wrapped in a `vbash` script (`configure`, the lines, `commit`, `save`) and run in the container under the `vyattacfg` group (the docs' recommendation for config scripts). A failed `commit` is discarded and the push fails.
- **Console:** command mode runs `vbash` with the VyOS script template and `run <command>`; the interactive PTY is `su - vyos`, the docs' way to reach the CLI.
- **Capture:** unsupported (the capture image is FRR-only).

## Status

Written and statically checked on Windows. **Not built or run**: no podman and no ISO there, so the image build, systemd boot, the `commit`/`save` exit codes and interface discovery for links attached after boot (`eth1..`) are UNVERIFIED and covered only by unit tests with fakes. Memory limit (512 MB) is a guess, not a documented minimum.
