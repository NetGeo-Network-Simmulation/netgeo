*Bahasa: [Indonesia](README.md) | English*

<div align="center">

# NetGeo

**Design, simulate and plan large networks in one self-hosted workspace.**

Packet-level simulation, real NOS emulation, rack/physical/3D planning and GIS, side by side.

[![CI](https://github.com/NetGeo-Network-Simmulation/netgeo/actions/workflows/backend.yml/badge.svg)](https://github.com/NetGeo-Network-Simmulation/netgeo/actions)
[![Release](https://img.shields.io/github/v/release/NetGeo-Network-Simmulation/netgeo?include_prereleases)](https://github.com/NetGeo-Network-Simmulation/netgeo/releases)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)
![Python](https://img.shields.io/badge/python-3.12+-blue)
![React](https://img.shields.io/badge/react-18-61dafb)

</div>

<!-- TODO(screenshot): hero image, e.g. .github/assets/hero.png - topology canvas + map + 3D rack in one view.
     Do not reference docs/ (local-only). Add the file, then replace this comment with an <img> tag. -->

---

## What it is, in 30 seconds

NetGeo is for **network engineers who design large wireless, backbone and datacenter networks** and
want to check the design before touching hardware. You draw a topology (or import a real device
config) and then work on it from four angles in one app:

1. **Simulate** - a deterministic, packet-level netstack (VLAN, STP, OSPF, IS-IS, BGP, MPLS, VXLAN/EVPN,
   NAT, ACLs, QoS...) in the spirit of Packet Tracer, with packet capture and a per-device console. Ask
   "can A reach B?" and get the routing decisions as evidence.
2. **Emulate** - run real routing software (FRR, BIRD, Open vSwitch, plus VyOS and Nokia SR Linux from images you build or supply)
   in rootless Podman containers, and compare it with the simulator.
3. **Plan the physical network** - racks, power, fiber budgets, and 3D device models built from a library of
   vendor equipment records.
4. **Plan on a map** - sites, RF links and coverage, elevation profiles, offline basemaps (GIS).

It also generates multi-vendor configs from one intent, imports configs into a "digital twin", and
includes lab/grading features for teaching. Release channel: **beta** (see the honest status table below).

<!-- TODO(screenshot): .github/assets/topology.png (canvas + console), .github/assets/rack-3d.png (rack elevation),
     .github/assets/map-rf.png (map with RF link). -->
*Screenshots are being prepared.*

---

## About / Ownership

- **What it is:** an open-source lab for network simulation, real-NOS emulation, and physical/rack digital
  twins, for learning and network engineering. It started in a Politeknik Negeri Sriwijaya context.
- **Project owner and copyright holder:** Muhammad Surya Ragasin ([@suryaex](https://github.com/suryaex)).
- **Licence:** [Apache-2.0](LICENSE).
- **Trademarks:** vendor names and logos belong to their respective owners. Logos are outside the
  Apache-2.0 grant and are pruned from every published 3D model and bundle ([LEGAL.md](LEGAL.md)).
- **Contributing:** [CONTRIBUTING.md](CONTRIBUTING.md), the [Code of Conduct](CODE_OF_CONDUCT.md), and a
  [DCO](DCO) sign-off on every commit.

---

## Feature status

"Stable" means implemented for its documented scope, covered by CI tests and in regular use. "Beta"
means it works but has known gaps listed in the notes, or has not been validated beyond tests and the
oracle checks mentioned. "Planned" means it does not exist yet. The product as a whole is on the **beta**
channel.

| Area | Status | Notes |
|---|---|---|
| L2/L3 netstack: MAC learning, 802.1Q VLAN, STP/RSTP, LACP, static routing, NAT44, ACL, DHCP, DNS, dual-stack IPv4/IPv6 | Stable | Deterministic engine, pure Python |
| OSPF (multi-area, DR/BDR) | Stable | DR/BDR election matches FRR 10.7 in oracle tests |
| BGP (FSM, best-path, route reflectors, communities) | Beta | Oracle covers AS-path length and eBGP-over-iBGP; local-pref/ORIGIN/MED are configurable but not yet cross-checked against FRR |
| IS-IS, MPLS (LDP-lite, basic L3VPN), Segment Routing over OSPF, VXLAN/EVPN, VRRP | Beta | IS-IS is L2 single-area; LDP, VPNv4 and EVPN run over simplified side channels, not full sessions; no RSVP-TE, no EVPN Type-5 |
| QoS (DSCP queues, policing, shaping), TCP state machine, NAT64, NPTv6, DNS64 | Beta | Behavioural models, not byte-accurate transport stacks |
| Packet capture (pcapng export), per-device consoles (IOS-XE, EOS, Junos, RouterOS, VRP, SR OS style) | Beta | Console dialects approximate the real CLIs |
| Real NOS emulation (FRR, BIRD, Open vSwitch, VyOS, SR Linux via BYOI) | Beta | Linux with rootless Podman; images are not bundled (see [LEGAL.md](LEGAL.md)) |
| Config generation (13 target NOS templates) | Beta | Validated offline against Batfish and Nokia YANG models by dedicated CI workflows that are still being proven |
| Config import to digital twin + reachability | Beta | IOS-like and RouterOS dialects, partial parse by design |
| RF planning: path loss (FSPL, Okumura-Hata, COST-231, ITU-R P.1546 lite), PtP/PtMP, coverage raster, rain fade, elevation/LOS | Beta | Planning aid, not a replacement for licensed RF tools |
| Fiber budget, physical plant, racks, power | Beta | |
| Device library and 3D models | Beta | 159 vendor device records across 102 vendors (see [network/devices/bundles/INVENTORY.md](network/devices/bundles/INVENTORY.md)); evidence quality differs per record, and not every record has a 3D model yet |
| Lab and grading features, reports | Beta | |
| GIS map, offline MBTiles | Beta | Online tiles by default; offline needs a MBTiles file you provide |
| Native desktop app (AppImage, .deb, .rpm) | Beta | Verified on Linux |
| Native Windows installer | Beta | Built and checked, not yet verified end to end on real Windows |
| Native + Google Maps | Planned | No integration yet |
| Multi-tenant isolation in the shared server form | Planned | One instance, one data set |
| UI localization, device-pack library portal | Planned | |

Details of what the engine does not model are in [Known limits](#known-limits).

---

## Architecture at a glance

```
 Browser or native window            React 18 + TypeScript, Vite, React Flow, MapLibre GL, three.js
            |  REST + WebSocket
 FastAPI backend (backend/app)       API, auth, services, project store (PostgreSQL in Docker)
            |
   +--------+-------------------+------------------------------+
   |                            |                              |
 engine/netstack              engine/emulation              config-gen
 deterministic packet         Podman-managed NOS            Jinja2 templates:
 simulator (pure Python)      containers (FRR, BIRD...)     one intent -> many NOS configs

 network/devices   device packs (JSON + GLB models built with Blender), removable .ngpack bundles
```

An older flow-level `/simulate` engine is still present while its UI is phased out. Developer
documentation is in [dev-docs/](dev-docs/).

---

## Install

NetGeo ships in five forms. Read the table before you pick one — the sizes are
large on purpose (a real native window bundles a real Qt runtime; that is not a bug to "optimize
away").

| # | Form | Frontend | Backend | Map | Status |
|---|---|---|---|---|---|
| 1 | Native, fully offline | native window | local | open-source tiles | **ready with a local MBTiles file** — local engine + socket; without one, only the basemap falls back online |
| 2 | Native + Google Maps | native window | local | Google Maps API | **not built** — no integration exists |
| 3 | Native + remote backend | native window | your server | online | **ready** — select a server in `Settings → Runtime`; REST and WebSocket switch together |
| 4 | Headless | browser | local | online or local | **works today** — `--no-window` (see below) |
| 5 | Full online | browser | your server | online | **works today** — this is the Docker install below |

### Download a release (fastest path)

Grab the latest tag's assets from [Releases](https://github.com/NetGeo-Network-Simmulation/netgeo/releases/tag/v1.2.125.2):

| Asset | Platform | What it is |
|---|---|---|
| `NetGeo-x86_64.AppImage` | Linux | Native Qt window, no install step — `chmod +x`, run it |
| `netgeo_1.2.125.2_amd64.deb` | Debian/Ubuntu | `apt` installs the Qt dependencies |
| `netgeo-1.2.125.2-1.x86_64.rpm` | Fedora/RHEL | `dnf` installs the Qt dependencies |
| `netgeo-1.2.125.2-setup.exe` | Windows | Native-window installer — still needs real Windows QA |
| `netgeo-linux-x86_64.tar.gz` | Linux | Onedir bundle, extract and run `netgeo` |

The AppImage, exe, and tarball are all the native-window path (forms #1/#2/#3 above, minus the
parts not built yet — today they behave like form #4, backend local, map online). See
`packaging/README.md` for what each asset contains and how it's built.

On Fedora, RHEL, Debian, or Ubuntu, prefer the `.deb`/`.rpm` over the AppImage. These packages
declare their dependencies, so `apt`/`dnf` install the Qt/QtWebEngine runtime for you — instead of
bundling everything itself the way the AppImage does.

```
sudo apt install ./netgeo_1.2.125.2_amd64.deb    # Debian, Ubuntu
sudo dnf install ./netgeo-1.2.125.2-1.x86_64.rpm # Fedora, RHEL
```

Uninstall anytime with `apt remove netgeo` / `dnf remove netgeo` — both only remove the files they
installed under `/opt` and `/usr`, never touching `~/.config/netgeo/`, so your offline map survives.

### Docker / server install (form #5 — full online)

This is what you want for a shared, browser-accessed instance.

**Prerequisites:** Git, Docker + Docker Compose, a free port **8090** (override with `HTTP_PORT`).
On Linux the installer auto-installs Docker (Fedora, Ubuntu, Debian, RHEL, Arch); on Windows/macOS
install Docker Desktop first.

```bash
curl -fsSL https://raw.githubusercontent.com/NetGeo-Network-Simmulation/netgeo/main/bootstrap.sh | bash
```

or manually:

```bash
git clone https://github.com/NetGeo-Network-Simmulation/netgeo.git
cd netgeo
./install.sh          # Linux / macOS
.\install.ps1         # Windows PowerShell
```

The installer generates secrets, builds the stack (PostgreSQL + FastAPI + React behind nginx),
waits for `/api/health`, and prints:

```
On this machine  ->  http://localhost:8090
On the network   ->  http://<LAN-IP>:8090
API docs         ->  http://<LAN-IP>:8090/docs
```

| Command | Effect |
|---|---|
| `./install.sh --rebuild` | Force rebuild, no cache |
| `./install.sh --down` | Stop the stack |
| `./install.sh --reset` | Stop and delete all data |
| `HTTP_PORT=9000 ./install.sh` | Use a different port |
| `./uninstall.sh` | Uninstall, keep data + system config |
| `./uninstall.sh --purge` | Full clean — data volumes, local images, update-watcher, firewall rule, `/var/lib/netgeo` |

> Deleted the repo folder already? `--purge` still finds NetGeo's Docker footprint by name:
> ```bash
> curl -fsSL https://raw.githubusercontent.com/NetGeo-Network-Simmulation/netgeo/main/uninstall.sh | sudo bash -s -- --purge --yes
> ```

<details>
<summary>Run backend / frontend directly (development)</summary>

```bash
# Backend
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000   # http://localhost:8000/docs
pytest -q

# Frontend
cd frontend
npm install
npm run dev                                 # http://localhost:5180
```

</details>

### Headless mode (form #4)

Backend runs local, UI opens in your regular browser instead of a native window — the honest
choice when you don't want a desktop dependency, or you're on a box with no display at all:

```bash
python packaging/launcher.py --no-window
NETGEO_NO_WINDOW=1 python packaging/launcher.py   # same thing, for systemd units
```

### Native runtime: local or remote sockets

In **Settings → Runtime**, profile #1 uses same-origin REST and WebSockets on the native launcher's
random loopback port. Profile #4 also defaults to same-origin, or can use a separate loopback engine
such as `http://127.0.0.1:8000` (localhost, 127.0.0.1, or [::1] only). Profiles #3 and #5 accept
a server origin with an optional port, such as `https://netgeo.example.com:8443`. Settings displays
the host and port; `/api` and WebSockets share that endpoint. A configured endpoint is health-checked
before it is saved and the client reloads. The remote server must run this
release or newer so it accepts the native loopback CORS origin. Profile #2 remains disabled until
Google Maps and API-key management exist; profile #4 still starts with `--no-window`. To start the
native app directly against a remote engine without running the bundled backend, use
`netgeo --engine-origin https://host:port` or
`NETGEO_ENGINE_ORIGIN=https://host:port netgeo`. The launcher verifies `/api/health`, serves only the
local frontend, and pairs REST and WebSocket with the same remote origin. Headless-local can pin its
endpoint with `--engine-host` and `--engine-port` (or their environment equivalents). Switching in
Settings inside the native window starts and readies the new runtime, persists the profile, then
gracefully stops the old runtime; a failed transition keeps the current runtime alive.

### Offline map region

The backend can serve basemap tiles from a local `.mbtiles` file instead of the internet
(`GET /api/maps/tiles/{z}/{x}/{y}`); the frontend switches to it automatically when one exists and
falls back to online tiles the moment it doesn't — no curated regions are hosted anywhere, so you
bring the file or a URL to fetch it from:

```bash
./install.sh --offline-map=/path/to/region.mbtiles
./install.sh --offline-map-url=https://example.org/region.mbtiles
./install.sh --no-offline-map          # skip, no prompt
```

The Windows installer asks the same question in a wizard page. To add or remove a map after the
fact, just drop or delete the file — no installer needed:

```bash
mkdir -p ~/.config/netgeo
cp my-region.mbtiles ~/.config/netgeo/offline-map.mbtiles   # install
rm ~/.config/netgeo/offline-map.mbtiles                      # remove, back to online tiles
```

Full detail (file locations, fallback rules, how the Windows wizard is wired) is in
[`packaging/README.md`](packaging/README.md).

---

## Why the engine is worth trusting

Most simulators are only consistent with themselves. NetGeo also runs **oracle tests**: the same
topology runs once in the deterministic Python engine and once in a real **FRR 10.7** container,
and the results are compared against the RFC rules, not CLI formatting or timing.

| Comparison | RFC rule | Result |
|---|---|---|
| OSPF DR/BDR election (RFC 2328 §9.4/§7.3), non-preemptive | Who is elected, and a higher-priority router arriving later does not displace the incumbent | **Match** |
| BGP best-path - shortest AS-path | The route with the shorter AS-path wins | **Match** |
| BGP best-path - eBGP over iBGP | eBGP-learned routes are preferred over iBGP when all else is equal | **Match** |

Zero mismatches across the cases run so far. See
[`backend/tests/ORACLE_HARNESS.md`](backend/tests/ORACLE_HARNESS.md) for how a case is built. The
remaining tie-breakers (local-pref, ORIGIN, MED) can be configured since v1.2.123, but their oracle
cases are not written yet. Oracle workflows run on demand and weekly and are not a required check.

Start-up takes under 3 seconds and idle memory stays under 300 MB.

---

## Known limits

Stated plainly, because a missing feature you know about beats a claimed one that breaks:

- IS-IS is level-2 single-area only (no L1, no CSNP/PSNP resync). LDP is "lite" (no real LDP session);
  VPNv4 and EVPN routes travel on a simplified side channel rather than full MP-BGP sessions.
- No RSVP-TE and no EVPN Type-5 or anycast gateway.
- QoS and TCP are behavioural models; TCP is not a byte-accurate transport stack.
- BGP local-pref/ORIGIN/MED have not been cross-checked against FRR yet; defaults stay local-pref 100,
  origin IGP, MED 0.
- Config import understands IOS-like and RouterOS configs only, and ignores stanzas it does not know.
- The Windows installer has been built and checked but never run end to end on a real Windows machine.
- The shared server form (#5) has no multi-tenant isolation.
- Form #2 (Google Maps) does not exist, and form #1 needs a MBTiles file you install to be fully offline.
- Emulation needs rootless Podman, so it is Linux-only.

---

## Roadmap

Direction, not a promise or a schedule:

- **Engine:** oracle cross-checks for the remaining BGP tie-breakers, real MP-BGP sessions for VPNv4/EVPN, IS-IS level 1, more
  protocol coverage checked against real NOS containers.
- **Distribution:** end-to-end verification of the Windows (and later macOS) native builds, an offline basemap bundle that needs no
  network, and the Google Maps form.
- **Device library:** raise the evidence quality of the 159 device records, add vendor packs as removable `.ngpack` bundles,
  and add outdoor site and tower placement.
- **Emulation:** more vendor NOS through bring-your-own-image, and simulated administrator desktops.
- **Product:** UI localization and a browsable device-pack library.

---

## Tech stack

**Backend:** Python 3.12+, FastAPI (async), Pydantic, PostgreSQL, Pytest. **Frontend:** React 18 +
TypeScript, Vite, Zustand, React Flow, MapLibre GL, three.js, Tailwind CSS. **Infra:** Docker Compose behind
nginx; native packaging with PyInstaller + Qt (pywebview); rootless Podman for NOS emulation.

---

## Contributing, security, licence

- **Contributing:** start with [CONTRIBUTING.md](CONTRIBUTING.md) (local setup, CI commands, branch/PR flow).
  Commits need a [DCO](DCO) sign-off (`git commit -s`); please follow the [Code of Conduct](CODE_OF_CONDUCT.md). Developer docs: [dev-docs/](dev-docs/).
  Bugs and ideas: [Issues](https://github.com/NetGeo-Network-Simmulation/netgeo/issues).
- **Security:** please report vulnerabilities privately, see [SECURITY.md](SECURITY.md).
- **Licence:** [Apache-2.0](LICENSE) - Copyright 2026 Muhammad Surya Ragasin and NetGeo contributors
  ([NOTICE](NOTICE)). Third-party licences: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and the
  [SBOM](sbom/netgeo.cdx.json).
- **Trademarks, logos, NOS images, map tiles:** [LEGAL.md](LEGAL.md). Vendor names are trademarks of their
  owners; no proprietary NOS images are bundled; map tile terms are the operator's responsibility.

Built by Muhammad Surya Ragasin (Politeknik Negeri Sriwijaya, D4 Telecommunication Engineering).
