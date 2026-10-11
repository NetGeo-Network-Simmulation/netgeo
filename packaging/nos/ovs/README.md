# Local Open vSwitch image

An emulated L2 switch for NetGeo's `ovs` kind (N-4). Build explicitly from the repository root:

```
podman build -t localhost/netgeo/ovs:2.17.12 -f packaging/nos/ovs/Containerfile packaging/nos/ovs
```

NetGeo uses this image only when it already exists locally. Without it, a lab containing an `ovs` node is refused with an "unsupported: build the local OVS image" error; NetGeo never pulls it. If the lab was started before the image was built, call `POST /api/lab/{project_id}/rebuild`. The image is local-only: not bundled, not published.

## What is in it

- Alpine 3.22 base pinned **by digest** (`sha256:5291449c...`, the multi-arch index for `alpine:3.22`, resolved from the registry on 2026-10-10).
- `openvswitch=2.17.12-r0` pinned by apk version. Alpine keeps one revision per branch, so a security bump makes the build fail loudly; update the pin and re-review then.
- `entrypoint.sh` starts `ovsdb-server`, creates bridge `br0` with `datapath_type=netdev` (userspace datapath, no kernel module needed; `dpif-netdev` is compiled into Alpine's `ovs-vswitchd`), then runs `ovs-vswitchd` in the foreground.

## Capabilities

`NET_ADMIN` + `NET_RAW` only (the kind registry in `backend/engine/emulation/kinds.py`): the netdev datapath reads and writes ports over `AF_PACKET`. No `SYS_ADMIN`, no `--privileged`. The kind also hands the container the host's `/dev/net/tun` (`devices`): `br0`'s own internal port is a tap, and without the device `ovs-vswitchd` fails to create the bridge at all (`failed to create bridge br0`), so no port forwards. The switch still has no management IP of its own.

## Licence and publication

Open vSwitch is Apache-2.0 (Alpine packages it unmodified); Alpine itself is a mix of permissive and GPL packages. Because the image is never bundled or published, no redistribution obligations arise. **Publishing it needs an SBOM, a notices file and a source review first** (see `packaging/nos/frr-capture/README.md` and the CI SBOM step for the pattern).

## Status

Written and statically checked on Windows. Not built or run there: no podman. The CI step `Build local OVS image` and `pytest tests/test_ovs_e2e.py` are non-blocking until they have gone green on a Linux runner.
