# Local BIRD image

An emulated router for NetGeo's `bird` kind (the second routing NOS beside FRR). Build explicitly from the repository root:

```
podman build -t localhost/netgeo/bird:3.3.3 -f packaging/nos/bird/Containerfile packaging/nos/bird
```

NetGeo uses this image only when it already exists locally. Without it, a lab containing a `bird` node is refused with an "unsupported: local image is not built" error; NetGeo never pulls it. If the lab was started before the image was built, call `POST /api/lab/{project_id}/rebuild`. The image is local-only: not bundled, not published.

## What is in it

- Alpine 3.22 base pinned **by digest** (`sha256:5291449c...`, the same multi-arch index digest as `packaging/nos/ovs`).
- BIRD **3.3.3** built from the upstream tarball (`pkg.labs.nic.cz/archive/bird/`, the file `bird.nic.cz/download/` redirects to) in a build stage, because Alpine 3.22 only packages 3.1.4. The tarball is pinned by sha256 (`7e8b28a1...`, computed on 2026-10-14: upstream publishes no checksum or signature, so it is trust-on-first-fetch; a changed hash means re-review). Configured `--disable-libssh` (no RPKI-over-SSH). Only `bird` and `birdc` are copied to the runtime stage, with `ncurses-libs=6.5_p20250503-r0` and `readline=8.2.13-r1` pinned by apk version (Alpine keeps one revision per branch, so a security bump fails the build loudly; update the pin and re-review then).
- `entrypoint.sh` writes a minimal `/etc/bird.conf` (device protocol only) if none exists, then runs `bird -f -c /etc/bird.conf -s /run/bird.ctl` as PID 1. The control socket is pinned; NetGeo calls `birdc -s /run/bird.ctl`.

## How NetGeo drives it

- **Addressing / ping:** same per-link /29 and OVS-segment addressing as FRR. `ping` runs inside the container, so FRR to BIRD, BIRD to BIRD and either through an `ovs` switch all work.
- **Config push:** the text is uploaded to a temporary file, checked with `bird -p -c`, moved to `/etc/bird.conf` and applied with `birdc configure`. A failed reload restores the previous file. `config-gen/templates/bird.j2` renders router id, kernel sync, static routes and OSPFv2 (all `eth*` links in one area; see the `ponytail:` note in the template).
- **Console:** command mode is `birdc -s /run/bird.ctl <command>`; the interactive PTY opens `birdc`.
- **Capture:** unsupported (the capture image is FRR-only); the API answers 422.

## Capabilities

`NET_ADMIN` (kernel route sync) + `NET_RAW` (OSPF raw sockets) only, 64 MB (the kind registry in `backend/engine/emulation/kinds.py`). No `SYS_ADMIN`, no `--privileged`.

## Licence and publication

BIRD is GPL-2.0-or-later and is built here unmodified from the upstream tarball; Alpine itself is a mix of permissive and GPL packages. Because the image is never bundled or published, no redistribution obligations arise. **Publishing it needs an SBOM, a notices file and a GPL corresponding-source review first** (see `packaging/nos/frr-capture/README.md` and its CI SBOM step for the pattern).

## Status

Built and run live (rootless podman 5.8.7 on WSL2 Fedora 44, 2026-10-14): `bird --version` prints 3.3.3, `birdc -s /run/bird.ctl show status` answers, and `pytest tests/test_bird_e2e.py` (FRR and BIRD ping each other) passes. The entrypoint must have LF line endings: a CRLF checkout (Windows `core.autocrlf`) makes the container fail with `exec ...: No such file or directory`, which `.gitattributes` now prevents.
