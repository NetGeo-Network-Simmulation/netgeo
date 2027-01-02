"""NOS kinds that run the user's own image in a virtual machine (QEMU/KVM) or in Dynamips.

Same rule as :mod:`engine.emulation.kinds`: a key not listed here does not exist. NetGeo never ships,
downloads or copies an image; every kind is BYOI (``app.services.byoi``) and needs the user's own
acknowledgement of the vendor licence. The numbers are defaults the user may change within the quota.
``doc`` is the official page a fact was read on; ``verified=False`` marks what was not read there.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

NIC_MODELS = ("virtio-net-pci", "e1000", "vmxnet3", "rtl8139")
DISK_BUSES = ("virtio", "ide", "sata")
MAX_NICS = 16


@dataclass(frozen=True, slots=True)
class VmKind:
    label: str
    engine: Literal["qemu", "dynamips", "virtualbox"]
    nos: str  # suggested Node.nos (a label; the VM itself decides its CLI)
    ram_mb: int
    vcpus: int = 1
    nic_model: str = "virtio-net-pci"
    nics: int = 4
    disk_bus: str = "virtio"
    ports: tuple[str, ...] = ()  # one "{n}" pattern per leading NIC, the last one repeats
    first: int = 0  # number the repeating pattern starts at
    nested: bool = False  # the guest itself needs hardware virtualisation
    smbios: str = ""  # QEMU -smbios value the guest reads to know what it is
    vendor_url: str = ""  # the vendor's official image/licence page
    doc: str = ""
    verified: bool = False
    note: str = ""

    @property
    def requires_ack(self) -> bool:  # same attribute as KindSpec: BYOI treats both alike
        return True

    @property
    def license_class(self) -> str:
        return "eula"

    def port_names(self, count: int) -> list[str]:
        *fixed, last = self.ports or ("eth{n}",)
        fixed = fixed[:count]
        return [*fixed, *(last.format(n=self.first + i) for i in range(count - len(fixed)))]


_JUNOS = {"engine": "qemu", "nos": "junos", "ram_mb": 5120, "vcpus": 4, "nics": 11, "ports": ("fxp0", "ge-0/0/{n}"),
          "nested": True, "vendor_url": "https://www.juniper.net/us/en/dm/vjunos-labs.html"}

VM_KINDS: dict[str, VmKind] = {
    "qemu": VmKind("Generic QEMU VM", "qemu", "forgeos", 1024, ports=("eth{n}",)),
    "linux": VmKind("Generic Linux", "qemu", "frr", 512, ports=("eth{n}",)),
    # doc: RAM >= 256 MB for RouterOS 7, recommended 1024 MiB; virtio/e1000/vmxnet3 NICs; IDE/SATA/virtio disks.
    # Port naming ether1.. is the RouterOS default.
    "chr": VmKind("MikroTik RouterOS CHR", "qemu", "routeros", 1024, nics=8, ports=("ether{n}",), first=1,
                  vendor_url="https://help.mikrotik.com/docs/spaces/ROS/pages/18350234/Cloud+Hosted+Router+CHR",
                  doc="https://help.mikrotik.com/docs/spaces/ROS/pages/18350234/Cloud+Hosted+Router+CHR",
                  verified=True, note="Without a licence each interface uploads at 1 Mbit/s."),
    # Measured: RouterOS 7.24.7 x86 installed disk boots to its serial login with IDE + e1000 (a virtio disk is
    # refused by its own installer: no hardware id).
    "routeros-x86": VmKind("MikroTik RouterOS x86", "qemu", "routeros", 512, nic_model="e1000", nics=4, disk_bus="ide",
                           ports=("ether{n}",), first=1, vendor_url="https://help.mikrotik.com/docs/spaces/ROS/pages/18350234/Cloud+Hosted+Router+CHR", verified=True,
                           note="Runs for 24 hours without a licence."),
    # doc (search result of the KVM deployment guide): 5 GB and four cores minimum, VT-x.
    # Measured on vjunos-router 26.2R1-S2.3 (tests/test_vm_real.py): with this smbios and NIC order (first NIC = fxp0,
    # second = ge-0/0/0) it boots, commits and pings CHR over ge-0/0/0 (5120 MB, 4 vCPU, ~505 s to commit).
    # UNVERIFIED for vjunos-switch: the same NIC order and smbios (the common lab values, not read in Juniper's docs).
    "vjunos-switch": VmKind("Juniper vJunos-switch", smbios="type=1,product=VM-VEX", doc="https://www.juniper.net/documentation/us/en/software/vjunos/"
                            "vjunos-switch-kvm/topics/vjunos-switch-hardware-software-requirements-kvm.html", **_JUNOS),
    "vjunos-router": VmKind("Juniper vJunos-router", smbios="type=1,product=VM-VMX,family=lab", doc="https://www.juniper.net/documentation/us/en/software/"
                            "vjunos-router/vjunos-router-kvm/topics/vjunos-router-kvm-hw-requirements.html", **_JUNOS),
    # UNVERIFIED: Arista's page could not be read; values are the usual lab ones.
    "veos": VmKind("Arista vEOS-lab", "qemu", "eos", 2048, vcpus=2, nic_model="e1000", nics=9, disk_bus="ide",
                   ports=("Management1", "Ethernet{n}"), first=1,
                   vendor_url="https://www.arista.com/en/support"),
    # doc: permanent trial = 1 CPU, 2 GB, 3 interfaces. UNVERIFIED: virtio and the port1.. naming order.
    "fortigate": VmKind("Fortinet FortiGate-VM", "qemu", "forgeos", 2048, nics=3, ports=("port{n}",), first=1,
                        vendor_url="https://support.fortinet.com/",
                        doc="https://docs.fortinet.com/document/fortigate/7.6.4/administration-guide/441460",
                        note="The permanent trial is limited to 1 CPU, 2 GB and 3 interfaces."),
    # doc: 4 GB RAM and 10 GB storage minimum.
    "vyos": VmKind("VyOS", "qemu", "vyos", 4096, vcpus=2, ports=("eth{n}",), vendor_url="https://vyos.io/legal",
                   doc="https://docs.vyos.io/en/latest/installation/install.html", verified=True),
    # Not an image: a machine of the user's own VirtualBox (``VmConfig.image`` is its UUID), see vbox_adaptor.
    "virtualbox": VmKind("VirtualBox machine", "virtualbox", "frr", 1024, nics=1, ports=("Adapter {n}",), first=1,
                         doc="https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/networkingdetails.html",
                         verified=True, note="RAM, CPUs and disks are set in VirtualBox, and its window is the screen."),
}

# --- Dynamips -----------------------------------------------------------------------------------
# Platform and driver names are what `dynamips -P <p> --help` (0.2.23) lists; drivers it marks NOT WORKING are out.
ETH_PORTS = {  # Ethernet ports per module driver; a driver not here carries no Ethernet
    "NM-1E": 1, "NM-4E": 4, "NM-1FE-TX": 1, "NM-16ESW": 16, "Leopard-2FE": 2, "GT96100-FE": 2,
    "C7200-IO-FE": 1, "PA-FE-TX": 1, "PA-4E": 4, "PA-8E": 8,
    "CISCO2600-MB-1E": 1, "CISCO2600-MB-2E": 2, "CISCO2600-MB-1FE": 1, "CISCO2600-MB-2FE": 2,
    "C1700-MB-1ETH": 1, "C1710-MB-1FE-1E": 2,
}
_FAST = {"NM-1FE-TX", "NM-16ESW", "Leopard-2FE", "GT96100-FE", "C7200-IO-FE", "PA-FE-TX", "CISCO2600-MB-1FE",
         "CISCO2600-MB-2FE", "C1700-MB-1ETH", "C1710-MB-1FE-1E"}
_C3700 = ("NM-1FE-TX", "NM-16ESW", "NM-4T")


@dataclass(frozen=True, slots=True)
class DynamipsPlatform:
    arg: str  # dynamips -P
    slots: int  # slots beyond (or including) the built-in one
    modules: tuple[str, ...]  # allowed in slots 1.. (and 0 when nothing is built in)
    chassis: dict[str, str | None]  # chassis (-t) -> module built into slot 0
    default_chassis: str | None
    wics: tuple[str, ...] = ()


# Built-in slot-0 modules: the real dynamips 0.2.23 opened exactly these Ethernet ports for every platform and most
# chassis (run with a stub file, no router image).
PLATFORMS: dict[str, DynamipsPlatform] = {
    "c1700": DynamipsPlatform("1700", 1, (), {"1710": "C1710-MB-1FE-1E", **dict.fromkeys(
        ("1720", "1721", "1750", "1751", "1760"), "C1700-MB-1ETH")}, "1720", ("WIC-1T", "WIC-2T", "WIC-1ENET")),
    "c2600": DynamipsPlatform("2600", 2, ("NM-1E", "NM-4E", "NM-1FE-TX", "NM-16ESW"), {
        "2610": "CISCO2600-MB-1E", "2611": "CISCO2600-MB-2E", "2620": "CISCO2600-MB-1FE", "2621": "CISCO2600-MB-2FE",
        "2610XM": "CISCO2600-MB-1FE", "2620XM": "CISCO2600-MB-1FE", "2650XM": "CISCO2600-MB-1FE"}, "2610",
        ("WIC-1T", "WIC-2T")),
    "c2691": DynamipsPlatform("2691", 2, _C3700, {"2691": "GT96100-FE"}, None, ("WIC-1T", "WIC-2T")),
    "c3600": DynamipsPlatform("3600", 7, ("NM-1E", "NM-4E", "NM-1FE-TX", "NM-4T", "NM-16ESW"),
                              {"3620": None, "3640": None, "3660": "Leopard-2FE"}, "3640"),
    "c3725": DynamipsPlatform("3725", 3, _C3700, {"3725": "GT96100-FE"}, None, ("WIC-1T", "WIC-2T")),
    "c3745": DynamipsPlatform("3745", 5, _C3700, {"3745": "GT96100-FE"}, None, ("WIC-1T", "WIC-2T")),
    "c7200": DynamipsPlatform("7200", 7, ("PA-FE-TX", "PA-4E", "PA-8E", "PA-4T+", "PA-8T"),
                              {"7200": "C7200-IO-FE"}, None),
}
_SLOTS_BY_CHASSIS = {"3620": 2, "3640": 4, "3660": 7}

# RAM defaults: UNVERIFIED working values (the image decides what it needs).
for _p, _ram in (("c1700", 128), ("c2600", 128), ("c2691", 192), ("c3600", 192), ("c3725", 128), ("c3745", 256),
                 ("c7200", 512)):
    VM_KINDS[_p] = VmKind(f"Dynamips {_p}", "dynamips", "ios", _ram, nics=0, vendor_url="https://www.cisco.com/c/en/us/"
                          "about/legal/cloud-and-software/end_user_license_agreement.html",
                          note="You need your own licence for the image. " + (
                              "Tested with IOS 15.3 on two linked routers." if _p == "c7200" else
                              "NetGeo has tested this platform only with a stand-in."))

_IDLE_PC = re.compile(r"0x[0-9a-f]{8,16}")


def dynamips_layout(kind: str, chassis: str | None, slots: list[str | None], wics: list[str]):
    """Validate a Dynamips hardware choice. Returns ``(chassis, modules, wics, ports)``: modules as
    ``(slot, driver)``, ports as ``(name, slot, port)`` for every Ethernet port, in NIC order."""
    plat = PLATFORMS[kind]
    chassis = chassis or plat.default_chassis or next(iter(plat.chassis))
    if chassis not in plat.chassis:
        raise ValueError(f"{kind} has no chassis {chassis!r}; one of {', '.join(plat.chassis)}")
    builtin = plat.chassis[chassis]
    count = _SLOTS_BY_CHASSIS.get(chassis, plat.slots)
    chosen = [s or None for s in slots] + [None] * (count - len(slots))
    if len(chosen) > count:
        raise ValueError(f"{chassis} has {count} slots")
    if builtin:
        if chosen[0] not in (None, builtin):
            raise ValueError(f"slot 0 of {chassis} is fixed to {builtin}")
        chosen[0] = builtin
    for i, m in enumerate(chosen):
        if m and not (i == 0 and m == builtin) and m not in plat.modules:
            raise ValueError(f"{kind} slot {i} does not take {m!r}; one of {', '.join(plat.modules) or 'none'}")
    if len(wics) > 3 or any(w not in plat.wics for w in wics):
        raise ValueError(f"{kind} takes up to 3 WICs of {', '.join(plat.wics) or 'none'}")
    modules = [(i, m) for i, m in enumerate(chosen) if m]
    ports = [(f"{'FastEthernet' if m in _FAST else 'Ethernet'}{i}/{n}", i, n)
             for i, m in modules for n in range(ETH_PORTS.get(m, 0))]
    if kind == "c1700":  # the 1700 names its onboard port without a slot
        ports = [(f"FastEthernet{n}" if n == 0 else f"Ethernet{n}", i, n) for _, i, n in ports]
    return chassis, modules, list(wics), ports


def valid_idle_pc(value: str) -> bool:
    return bool(_IDLE_PC.fullmatch(value))


def port_names(kind: str, nics: int, chassis: str | None, slots: list, wics: list) -> list[str]:
    spec = VM_KINDS[kind]
    if spec.engine == "dynamips":
        return [p[0] for p in dynamips_layout(kind, chassis, slots, wics)[3]]
    return spec.port_names(nics)
