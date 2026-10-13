# Nokia SR Linux (bring your own image)

An emulated router for NetGeo's `srl` kind (SR Linux CLI, flat `set / ...` config). **You get the image yourself, under Nokia's terms; NetGeo never does.**

SR Linux is not SR OS. SR OS (`sros`) is the MD-CLI router and has no emulation kind here.

## What NetGeo does and does not do

- NetGeo **never downloads, pulls, bundles or republishes** SR Linux. There is no SR Linux image in this repository, in any installer, or in any release asset. The kind has no image tag in code: it runs only the image **you** registered and acknowledged.
- Nokia says on the project page that the image is publicly available with no registration or contract. NetGeo still treats it as proprietary: the image's licence text and any right to redistribute the binary are not something this project has verified. So the kind is `license_class="eula"`, `bundlable=False`.
- A lab containing an `srl` node is refused until you have registered an image **and** acknowledged its EULA (the acknowledgement is per user, and only a hash of the text you were shown is stored).

## Get and register the image

1. Use only Nokia's own pages: the image project at <https://github.com/nokia/srlinux-container-image> (it names the registry and the release tags), the docs at <https://documentation.nokia.com/srlinux/>, and the lab guide at <https://learn.srlinux.dev/>. Fetch the image yourself with your own container tooling into your **rootless podman** store, and read the licence terms that apply to it. This file deliberately gives no download command.
2. Register it by a reference that already exists in your local store: `POST /api/emulation/images` with `{"image_ref": "<your local ref>", "kind": "srl"}`. NetGeo records the image ID and digest and runs that ID, so a later re-tag cannot swap the image.
3. Acknowledge the EULA: `POST /api/emulation/images/{id}/ack` with the text you read and Nokia's official page for it.
4. Start the lab. If it was started earlier, call `POST /api/lab/{project_id}/rebuild`.

## Host requirements

These are containerlab's checks for the same image (`nodes/srl/srl.go` in <https://github.com/srl-labs/containerlab>, and its SR Linux kind page):

- **SSSE3** on the CPU (the datapath needs it; hypervisor "default" CPU models often hide it, set the CPU type to `host`).
- **2 vCPU and 2 GB of available memory** at least. NetGeo gives the container a 2 GiB limit, which is **more than the default `EMUL_RAM_BUDGET_MB` (1536)**: raise that setting to 2048 or more (4096 for two SR Linux nodes and a router; each node reserves its limit), or the lab is refused with a RAM-budget error before anything starts. Measured: ~1.5 GB while booting, ~0.7 GB once idle.
- Without a Nokia licence file the datapath is limited to 1000 pps and `sr_linux` restarts weekly (containerlab kind page). Fine for config and control-plane labs; NetGeo does not mount a licence.

## How NetGeo drives it

Run flags and CLI usage follow containerlab's SR Linux node and Nokia's 26.7 docs; everything marked *measured* was run live (rootless podman 5.8.7 on WSL2 Fedora 44, image 26.7.2, default chassis 7220 IXR-D3L).

- **Run flags:** privileged (Nokia's own `docker run` example and containerlab both do this; in rootless podman it is bounded by your user namespace, and it works), user `0:0`, env `SRLINUX=1`, the six sysctls containerlab sets, and the start command `sudo -E bash -c 'touch /.dockerenv && /opt/srlinux/bin/sr_linux'`. No extra devices. *Measured:* ready ~30 s after start on a quiet host.
- **Ready check:** before a config push or a port hot-plug NetGeo waits (up to 5 minutes) for the `mgmt_server` application to report `running` and for the `ready_for_config` file to say the initial configuration loaded. It also refuses a node whose own first commit failed while booting (`Commit of initial factory configuration failed` in the management server log): *measured*, that happens on a busy host (three containers booting at once) and such a node later hangs on `commit now`. Remove it and start it again.
- **Chassis (`nos_type`):** a node's optional `nos_type` is containerlab's SR Linux `type` (`ixr-d1`, `ixr-d2`, `ixr-d2l`, `ixr-d3`, `ixr-d3l`, `ixr-d4`, `ixr-d5`, `ixr-6`, `ixr-6e`, `ixr-6e-gen3-qsfpdd`; table: `SRL_CHASSIS` in `backend/engine/emulation/kinds.py`). When set, NetGeo writes the chassis definition `sr_linux` reads from `/tmp/topology.yml` (Nokia's numbers, copied from containerlab `nodes/srl/topology/*.yml`, BSD-3-Clause) with a base MAC derived from the node id, before the container starts. Unset = the image's own default, which *measured* is a 7220 IXR-D3L. *Measured:* the seven 7220 IXR-D types boot and report their own platform (`info from state platform chassis type`). A type that needs a licence is refused at start unless `EMUL_SRL_LICENSE_FILE` points at your own licence file, which is then mounted read-only; NetGeo never ships one.
- **Console:** `sr_cli`; one-shot commands append the words (`sr_cli info flat ...` works without `-d`).
- **Config push:** the generated `nokia_srlinux.j2` text. Only `set /` and `delete /` lines are accepted. The lines are run with `commit validate` and `discard now`; only if that is clean, again with `commit now` (`sr_cli -ed`). *Measured:* a good push takes ~10-15 s and the CLI answers `All changes have been committed. Leaving candidate mode.`; a bad one fails with the CLI's own line (`At line 2: Error: Failed to parse value ...`), exit code 1, and nothing is applied. Every `sr_cli` run is bounded by `timeout` (120 s for a session): *measured*, on a busy host `commit now` applied the config and then never returned. A failed push discards the candidate. The startup config is not saved.
- **Data ports:** SR Linux only sees ports named `e1-N` (`ethernet-1/N`; breakout `e1-N-M` is UNVERIFIED). NetGeo creates the link interface under that name (`interface_name` in the libpod network-connect request) from the native name config-gen writes, and **only once the node is ready**: *measured*, ports present while it boots crash its datapath (`sr_xdp_lc` assert, then ports show `port-not-present`), ports hot-plugged afterwards come up.
- **TX checksum offload:** the Linux peer of an SR Linux port gets `tx off` (ethtool, or a python3 ioctl when the image has no ethtool, as FRR's). *Measured:* without it ICMP passes but every TCP segment from a kernel-stack peer is dropped, so BGP never establishes; containerlab does the same. It is redone after an FRR config push restarts the container. Images with neither tool (BIRD, OVS) log a warning and keep TCP to SR Linux broken.
- **Capture:** unsupported (no capture image for this kind).

## Known limits

- **L3VPN needs an IP-VPN chassis, and those need a Nokia licence.** `l3vpn-ipv4-unicast` and `bgp-ipvpn` need the platform feature `ipvpn`. Nokia's VPN Services Guide lists IP-VPN on 7250 IXR Gen 2 / Gen 2c+ / Gen 3 and 7730 SXR only. *Measured* on the default 7220 IXR-D3L and on D1, D2, D2L, D3, D4 and D5: the commit is refused (`Wrong value for 'afi-safi-name' ... expected ipv4-unicast|ipv6-unicast|evpn|route-target`). *Measured* on ixr-6, ixr-6e (gen2cp and gen3) and ixr-x1b: `sr_app_mgr` kills the whole node ("killing all apps since license is in violation") when no licence file is mounted, (ixr-10 and the 7220 IXR-H types also exit at start-up, for a reason that was not read), so no IP-VPN commit has ever been seen on a running node. Without a licence the generated config therefore omits the VPN lines (one comment line says why); with `nos_type` set to an IP-VPN chassis they are written. The mount path is containerlab's, `/opt/srlinux/etc/license.key`, but nothing here has run with a real licence: UNVERIFIED.
- The API's ping runs in the container's management namespace, not the data plane: ping *toward* an SR Linux loopback from another node works, ping *from* an SR Linux node does not exercise its ports.
- A link between an SR Linux port and an OVS segment is not supported (OVS segment addresses are put on the Linux interface, which SR Linux's datapath owns).
- Hot-plug waits for readiness, so wiring a lab blocks ~30-100 s per SR Linux node; two SR Linux nodes booting together on a busy VM can fail their own first commit.

The generated config is checked offline against Nokia's YANG models (`backend/tests/test_srl_yang.py`) and live by `backend/tests/test_srl_live.py` and `test_srl_ebgp_live.py` (skipped unless the image is in the local store).
