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
- **2 vCPU and 2 GB of available memory** at least. NetGeo gives the container a 2 GiB limit, which is **more than the default `EMUL_RAM_BUDGET_MB` (1536)**: raise that setting to 2048 or more, or the lab is refused with a RAM-budget error before anything starts.
- Without a Nokia licence file the datapath is limited to 1000 pps and `sr_linux` restarts weekly (containerlab kind page). Fine for config and control-plane labs; NetGeo does not mount a licence.

## How NetGeo drives it

Everything below follows containerlab's SR Linux node and Nokia's 26.7 docs; none of it has been run by this project (see Status).

- **Run flags:** privileged (Nokia's own `docker run` example and containerlab both do this; in rootless podman it is bounded by your user namespace), user `0:0`, env `SRLINUX=1`, the six sysctls containerlab sets (`net.ipv4.ip_forward=0`, `net.ipv6.conf.{all,default}.accept_dad=0`, `net.ipv6.conf.{all,default}.autoconf=0`, `net.ipv6.conf.all.disable_ipv6=0`), and the start command `sudo -E bash -c 'touch /.dockerenv && /opt/srlinux/bin/sr_linux'` (the `touch` is containerlab's fix for non-Docker runtimes, which includes podman). No extra devices: containerlab hands SR Linux none.
- **Ready check:** before a config push NetGeo waits (up to 5 minutes, containerlab's budget) for the `mgmt_server` application to report `running` and for the `ready_for_config` file to say the initial configuration loaded.
- **Console:** `sr_cli`. One-shot console commands append the words (`sr_cli show version`).
- **Config push:** the generated `nokia_srlinux.j2` text. Only `set /` and `delete /` lines are accepted (the lines are fed to a CLI session, so anything else, such as `bash ...`, `quit` or a stray `commit`, is refused up front). The lines are run once with `commit validate` and `discard now`; only if that is clean, again with `commit now`. The CLI is `sr_cli -ed`, the same entry containerlab uses to load a `set` file in candidate mode. A failed push discards the candidate. The startup config is not saved: a container rebuild re-pushes.
- **Capture:** unsupported (no capture image for this kind).

## Status

Written and statically checked on Windows. **Not built or run**: no podman and no SR Linux image there, so all of the following are UNVERIFIED and covered only by unit tests with fakes:

- that a privileged container with these sysctls starts under **rootless** podman;
- what `-e` and `-d` mean for `sr_cli` (taken from containerlab; Nokia's docs do not describe them), what an error looks like in its output (the push fails on any line containing an error word, and on a missing "All changes have been committed" message), and whether the exit code is nonzero on a failed commit;
- **links do not carry traffic yet.** SR Linux sees data ports only under Linux names `e1-1`, `e1-2`, ... that exist at boot (containerlab kind page). NetGeo attaches per-link podman networks after start as `ethN`, which SR Linux does not map to `ethernet-1/N`. Config push, console and the control plane of a single node can work; a multi-node datapath needs a wiring step that this slice does not contain;
- boot time (300 s is a ceiling taken from containerlab, not a measurement) and real memory use (2 GiB is the documented floor, not a measurement).

The generated config is checked offline against Nokia's YANG models (`backend/tests/test_srl_yang.py`), which proves the paths and enum values exist in release 26.7.2 and nothing about whether a device commits it.
