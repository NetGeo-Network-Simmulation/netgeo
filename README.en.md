*[Bahasa Indonesia](README.md) | English*

<div align="center">

# NetGeo

**Design a network, test how it behaves, then build it with confidence.**

An open-source network lab that runs entirely on your own computer or server.

[![CI](https://github.com/NetGeo-Network-Simmulation/netgeo/actions/workflows/backend.yml/badge.svg)](https://github.com/NetGeo-Network-Simmulation/netgeo/actions)
[![Release](https://img.shields.io/github/v/release/NetGeo-Network-Simmulation/netgeo?include_prereleases)](https://github.com/NetGeo-Network-Simmulation/netgeo/releases)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)

<sub><!-- stats:begin -->v1.3.0 | 104 vendors | 175 device records | 270 modules | 170/175 devices with a model | 13 config targets | 2619 test functions<!-- stats:end --></sub>

</div>

NetGeo is made for network engineers and students. Draw the topology, configure it through each vendor's console, and watch every packet move, before a single device is bought or touched.

## Features

- **Topology.** A canvas for devices, cables, zones and notes, with undo/redo and project import and export.
- **Packet simulation.** VLAN, STP, LACP, OSPF, IS-IS, BGP, MPLS L3VPN, VXLAN/EVPN, NAT, ACL, DHCP and IPv6. Results are deterministic: the same scenario always gives the same answer.
- **Consoles for 14 NOS.** Cisco IOS, NX-OS and IOS-XR, Arista EOS, Juniper Junos, Huawei VRP, MikroTik RouterOS, FortiOS, PAN-OS, Nokia SR OS and SR Linux, VyOS, FRR and ZTE, each with its own syntax. Ready-made examples are in the [cheat sheet](network/cheatsheets/README.md) (in Indonesian).
- **Virtual PCs.** Linux and Windows consoles for testing the network from the user's side.
- **Analysis.** Capture packets per cable to pcapng, replay time, and trace the reason behind every routing decision.
- **Emulation.** Run FRR, BIRD, Open vSwitch or your own images in containers, QEMU and Dynamips (Linux, or Windows with WSL 2), and cable in machines from your own VirtualBox.
- **Configuration.** Write multi-vendor configuration from one design, or import what you already have.
- **Teaching.** Activities with automatic grading and PDF reports.

*The 3D Physical Plan and Maps can be tried today and are still being refined.*

## Evidence in numbers

Every chart is drawn automatically from the contents of this repository.

<p align="center">
  <img src=".github/readme/hero.en.svg" alt="NetGeo in numbers" width="720"><br>
  <img src=".github/readme/history.en.svg" alt="Growth of the device records over time" width="720"><br>
  <img src=".github/readme/nos.en.svg" alt="Depth of each NOS console" width="720"><br>
  <img src=".github/readme/categories.en.svg" alt="Device records per category" width="720"><br>
  <img src=".github/readme/3d.en.svg" alt="Share of devices with a 3D model" width="720"><br>
  <img src=".github/readme/evidence.en.svg" alt="Share of device facts checked against their source" width="720">
</p>

The simulator is also checked against real routers: the same topology runs in FRR and the OSPF and BGP results are compared. [ORACLE_HARNESS.md](backend/tests/ORACLE_HARNESS.md) explains how.

## Installation

### Desktop application

Download the file for your operating system from [Releases](https://github.com/NetGeo-Network-Simmulation/netgeo/releases).

| System | File | How to install |
|---|---|---|
| Windows 10/11 | `windows_amd64.exe` | Run it and follow the steps. No administrator rights needed. |
| Debian, Ubuntu | `linux_amd64.deb` | `sudo apt install ./netgeo_*_linux_amd64.deb` |
| Fedora, RHEL | `linux_amd64.rpm` | `sudo dnf install ./netgeo_*_linux_amd64.rpm` |
| Other Linux | `linux_amd64.AppImage` | `chmod +x netgeo_*.AppImage`, then run it |
| macOS | `macos_arm64.dmg` (Apple Silicon) or `macos_amd64.dmg` (Intel) | Drag NetGeo to Applications |

`arm64` builds for Linux and Windows are on the same page. Linux needs glibc 2.35 (amd64) or 2.39 (arm64).

**The first launch.** The installers are not digitally signed yet, so the operating system asks for confirmation. On Windows choose **More info > Run anyway**; on macOS open **System Settings > Privacy & Security > Open Anyway**. Check a download against `SHA256SUMS` on the release page.

### Sandbox: Linux and servers

One script installs and runs everything inside a container. Python, Node and every other library stay off your system. If neither Podman nor Docker is present, the script offers to install Podman.

```bash
git clone https://github.com/NetGeo-Network-Simmulation/netgeo.git
cd netgeo
./netgeo.sh app       # for this computer
./netgeo.sh server    # for the whole network, back up after a reboot
```

Open `http://localhost:8090`. On the first run the script prints a link for creating the administrator account. `./netgeo.sh stop` stops it, and `./netgeo.sh remove` deletes everything except your projects.

A server with PostgreSQL and in-app updates uses `install.sh`, or `install.ps1` on Windows; see the [installation guide](NetGeo/11_INSTALLATION.md). Offline maps are in the [packaging guide](packaging/README.md).

## Known limits

- IS-IS is level 2 with a single area. OSPFv3 and BGP for IPv6 are not simulated.
- FortiOS and PAN-OS blocking rules are stored but not enforced.
- BGP is not available in the ZTE console.
- Containers and virtual machines need Linux. On Windows NetGeo uses a Linux you have in WSL 2 (Settings > Runtime). Not in sandbox mode yet.
- The server edition does not separate data between users.

## Contributing

Start with [CONTRIBUTING.en.md](CONTRIBUTING.en.md) to set up a development environment, and [dev-docs](dev-docs/ARCHITECTURE.md) for the architecture. Report bugs and ideas in [Issues](https://github.com/NetGeo-Network-Simmulation/netgeo/issues). Report vulnerabilities privately as described in [SECURITY.en.md](SECURITY.en.md).

## License

[Apache-2.0](LICENSE). Copyright 2026 Muhammad Surya Ragasin and the NetGeo contributors. Third-party licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Vendor names and trademarks belong to their owners; see [LEGAL.md](LEGAL.md).

**Code signing policy:** [CODE_SIGNING_POLICY.en.md](CODE_SIGNING_POLICY.en.md). Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).
