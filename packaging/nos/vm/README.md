# Virtual machine nodes (QEMU/KVM and Dynamips)

A device with mode `emul` can run the network operating system image **you** supply. NetGeo ships, downloads, copies and
exports no image and no licence. Add the file in Settings, Network OS, "Add image" (full path, kind), accept the vendor's
licence, then choose it in the device's Properties.

## Needs

Linux, `qemu-system-x86_64`, `qemu-img`, access to `/dev/kvm` (group `kvm`), `bubblewrap` (recommended for QEMU, required
for Dynamips), `util-linux` (`prlimit`, `nsenter`). Without them, or on macOS, NetGeo explains what is missing and
everything else works as before.

### Windows: the engine in WSL 2

Settings, Runtime, "Virtual machines on Windows" runs the engine in a Linux the user already has (Python 3.12 or newer).
Code: `backend/app/services/wsl_host.py`, `_start_wsl_backend` in `packaging/launcher.py`.

- The window stays on Windows. The engine's source travels in the app (`wsl-engine.tar.gz`) and is unpacked, with its own
  Python environment, in `~/.local/share/netgeo/wsl-engine` of that Linux. Missing packages (apt or dnf) are installed
  as root only after the user presses the button that names them. Fedora has no Dynamips package: build it from source.
- Projects, account and preferences are the files of the Windows app, used through `/mnt`. Only one engine runs at a
  time; the launcher on Windows holds the lock. Saved VM disks stay in the Linux.
- Secrets go over stdin. The engine ends when that pipe closes, so it cannot outlive the app.
- Images may be given by their Windows path. They are read through WSL: the first router of a 131 MB IOS image took 41 s.
- Every start sets `/dev/kvm` to 0666 (systemd's own default). All WSL systems share one `/dev`, so the group that owns
  it changes with whichever system started last, and membership of `kvm` does not hold.
- The cloud node's NAT uplink (`netgeo-wire`) is not in the Windows package yet.

## VirtualBox machines

On the desktop app a device can also be a machine of the user's own VirtualBox (Properties, Mode EMUL, Image, "name
(VirtualBox)"), the way GNS3 does it. Code: `backend/engine/emulation/vbox_adaptor.py`. Measured on VirtualBox 7.2.20:
RouterOS 6.49 in VirtualBox on Windows got a DHCP lease from, and answered, a Cisco 7200 in Dynamips in WSL.

- VirtualBox runs the machine and shows its screen in its own window; RAM, CPUs and disks are set there.
- NetGeo's console is the machine's first serial port (COM1, 0x3F8), lent while it runs when the user has none there; VirtualBox
  connects to a port on the loopback (`tcpclient`). The system inside must have a login there: RouterOS has, Linux needs
  `console=ttyS0`.
- An adapter with a cable in NetGeo is attached to VirtualBox's "UDPTunnel" driver (one UDP datagram on the loopback =
  one frame). Other adapters keep the user's setting, so one can stay on NAT for the internet. What NetGeo changes is
  written down first and put back when the machine is off.
- Stop presses the power button and waits 30 s; a machine that stays on is saved (VirtualBox "saved state"), never cut
  off. Closing NetGeo leaves machines running; their adapters are given back the next time NetGeo starts VirtualBox use.
- With the Windows engine a VirtualBox machine reaches other VirtualBox machines. With the engine in WSL it also reaches
  QEMU, Dynamips and containers: frames go over the standard streams of `netgeo.exe vbox-wire`, no port is opened
  between Windows and WSL.
- VirtualBox listens on the tunnel's UDP port on all addresses of the computer (GNS3 has the same); Windows Firewall
  blocks it from outside by default.
- One machine is one device at a time; no linked clones and no serial console yet. VMware is not supported yet.

## Settings (environment)

| Variable | Default | Meaning |
|---|---|---|
| `NETGEO_VM` | `auto` | `auto`: only in the native desktop window. `on`: also on a server. `off`: never |
| `NETGEO_VM_IMAGE_DIR` | empty | The only folder images may come from. **Required when `NETGEO_VM=on` on a server**, where any signed-in user can start VMs and could otherwise attach any file the server can read |
| `NETGEO_VM_STORE` | `~/.local/share/netgeo/vms` | Saved disks (qcow2 overlays, Dynamips NVRAM) |
| `EMUL_VM_MAX`, `EMUL_VM_RAM_MB`, `EMUL_VM_VCPUS`, `EMUL_VM_DISK_GB` | 8, 0, 0, 20 | Per user: running VMs, total RAM (0 = 60 % of the computer), CPUs per VM (0 = all; twice that in total), saved disks |
| `EMUL_VM_RAM_RESERVE_MB` | 512 | Kept free, checked before every start |

## How it is isolated

- One process per VM, as the user, own process group, argv lists only. With bubblewrap: no network, no home directory,
  only the image (read-only), the VM's disk folder and its runtime folder are visible.
- QEMU runs with `-nodefaults`, `-no-user-config` and its seccomp sandbox. No SLIRP, bridge, tap, VNC or file sharing.
- NICs, console and QMP are unix sockets in a 0700 runtime folder. Links are a table inside NetGeo.
- Your image is opened read-only under a qcow2 overlay. It must be a plain file, raw (with a boot sector), qcow2 or a
  single-file VMDK, with no backing, data or parent file and no encryption. If the file changes it must be added again.
- A VM linked to a *container* reaches only what the lab routes. Podman gives each container a NATed `eth0`; traffic that
  enters through the VM's tap is refused the container's default route and podman's subnet (policy rules on the tap).
  NetGeo has no NAT/cloud node yet, so a lab has no way out.

## Limits

- VM to VM (QEMU and Dynamips in any mix): works, every NIC is a port of the same relay. VM to FRR, BIRD or VyOS
  container: works through a tap named `vm0`, `vm1`, ... in the container (give it its address there). VM to SR Linux:
  a tap named after the port (`ethernet-1/1` -> `e1-1`), made once SR Linux is ready; UNVERIFIED live (on the
  development machine every SR Linux commit failed in `log_mgr`, with or without a tap). VM to cEOS or OVS: not yet.
- VM to simulated devices: not possible yet. Design: a relay port owned by the simulator, a codec between simulator
  packets and Ethernet bytes (Ethernet, ARP, IPv4/IPv6, ICMP, UDP, TCP), and the simulator running on the wall clock
  while any of its devices is linked to a VM (today it runs on its own virtual clock).
- Link bandwidth, delay and loss are not applied to VM links; link up/down is. VM captures take the frames inside NetGeo.
- Deleting a device keeps its saved disk (a delete can be undone); erase disks in Properties.
- Dynamips was tested with one real image: c7200, IOS 15.3 (two linked routers, ping, saved configuration, idle-PC: CPU
  203 % -> 10 %). The other platforms have only run with a stand-in file.

## Dynamips: how it runs

The GNS3 architecture, written from the hypervisor protocol documentation (`README.hypervisor` shipped with dynamips,
plus replies measured on dynamips 0.2.23); no GNS3 or dynamips code is in NetGeo.

- `dynamips -H 127.0.0.1:<port>` runs as a *hypervisor*, one per user and image (GNS3's "one hypervisor per IOS"
  setting): many routers in one process, driven by text commands (`vm create`, `vm set_ios`, `vm slot_add_binding`,
  `nio create_unix`, `vm set_con_tcp_port`, `vm start`, ...). Replies: `101 <data>` lines, then `100-<text>` (OK) or
  `2xx-<text>` (error).
- It runs in bubblewrap with no network of its own: its control port and the routers' console ports exist only inside
  its namespace. NetGeo connects there with `nsenter` and receives the connected socket; nothing listens on this
  computer's loopback. It sees its image read-only, its runtime folder and `<store>/dynamips/` (router files) only.
- Links are unix NIOs to NetGeo's relay, like QEMU's NICs. Consoles are telnet streams; NetGeo drops the telnet
  commands and never forwards byte 0xff from a user.
- NVRAM, ROM and flash stay in `<store>/dynamips/<router>/`; when a router stops NetGeo also writes its configuration
  as text to `startup-config.cfg` there (`vm extract_config`).
- Ghost RAM: the first router of a hypervisor makes the ghost file (a throw-away router started with ghost status 1);
  later routers with the same RAM share it read-only.
- Idle-PC: "Find idle-PC" asks `vm get_idle_pc_prop` (about 10 s of sampling), applies the best value at once
  (`vm set_idle_pc_online`) and lists the others; click one to keep it after a restart.
- A router crash takes down its hypervisor and so the other routers of the same image: start them again.
