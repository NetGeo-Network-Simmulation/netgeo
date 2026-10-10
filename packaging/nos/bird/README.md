# Local BIRD image

An emulated router for NetGeo's `bird` kind (the second routing NOS beside FRR). Build explicitly from the repository root:

```
podman build -t localhost/netgeo/bird:3.1.4 -f packaging/nos/bird/Containerfile packaging/nos/bird
```

NetGeo uses this image only when it already exists locally. Without it, a lab containing a `bird` node is refused with an "unsupported: local image is not built" error; NetGeo never pulls it. If the lab was started before the image was built, call `POST /api/lab/{project_id}/rebuild`. The image is local-only: not bundled, not published.

## What is in it

- Alpine 3.22 base pinned **by digest** (`sha256:5291449c...`, the same multi-arch index digest as `packaging/nos/ovs`).
- `bird=3.1.4-r0` pinned by apk version (Alpine 3.22 `community`, checked in the APKINDEX on 2026-10-10). Alpine keeps one revision per branch, so a security bump makes the build fail loudly; update the pin and re-review then.
- `entrypoint.sh` writes a minimal `/etc/bird.conf` (device protocol only) if none exists, then runs `bird -f -c /etc/bird.conf -s /run/bird.ctl` as PID 1. The control socket is pinned; NetGeo calls `birdc -s /run/bird.ctl`.

## How NetGeo drives it

- **Addressing / ping:** same per-link /29 and OVS-segment addressing as FRR. `ping` runs inside the container, so FRR to BIRD, BIRD to BIRD and either through an `ovs` switch all work.
- **Config push:** the text is uploaded to a temporary file, checked with `bird -p -c`, moved to `/etc/bird.conf` and applied with `birdc configure`. A failed reload restores the previous file. `config-gen/templates/bird.j2` renders router id, kernel sync, static routes and OSPFv2 (all `eth*` links in one area; see the `ponytail:` note in the template).
- **Console:** command mode is `birdc -s /run/bird.ctl <command>`; the interactive PTY opens `birdc`.
- **Capture:** unsupported (the capture image is FRR-only); the API answers 422.

## Capabilities

`NET_ADMIN` (kernel route sync) + `NET_RAW` (OSPF raw sockets) only, 64 MB (the kind registry in `backend/engine/emulation/kinds.py`). No `SYS_ADMIN`, no `--privileged`.

## Licence and publication

BIRD is GPL-2.0-or-later and Alpine packages it unmodified; Alpine itself is a mix of permissive and GPL packages. Because the image is never bundled or published, no redistribution obligations arise. **Publishing it needs an SBOM, a notices file and a GPL corresponding-source review first** (see `packaging/nos/frr-capture/README.md` and its CI SBOM step for the pattern).

## Status

Written and statically checked on Windows. Not built or run there: no podman. The CI step `Build local BIRD image` and `pytest tests/test_bird_e2e.py` are non-blocking until they have gone green on a Linux runner. In particular `bird -p` / `birdc configure` output strings and the `bird.j2` syntax have only been checked against the unit tests' fakes.
