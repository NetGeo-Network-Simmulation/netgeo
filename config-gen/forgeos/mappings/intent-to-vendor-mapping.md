# Pemetaan Satu Intent → Banyak Vendor

Dokumen ini menunjukkan **field intent mana menghasilkan baris config mana** di tiap-tiap 7
template vendor, memakai contoh nyata dari `../examples/leaf-evpn-vxlan.yaml` (subset BGP+EVPN)
dan `../examples/pe-router-bgp-ospf.yaml` (subset OSPF+VRF). Ini adalah bukti konkret klaim
MASTER_SPEC §5: **"satu intent → banyak target NOS, dapat diverifikasi sebelum deploy."**

Sumber kebenaran pemetaan adalah kode template itu sendiri (`../../templates/*.j2`) — dokumen ini
adalah penjelasan naratif, bukan pengganti. Jika ada divergensi, **template yang menang**.

---

## Studi Kasus 1 — Field BGP Neighbor

**Intent (potongan dari `leaf-evpn-vxlan.yaml`):**
```yaml
bgp:
  asn: 65101
  router_id: "10.255.0.11"
  neighbors:
    - ip: "10.0.1.0"
      remote_as: 65000
      description: "underlay to SPINE1"
      evpn: true
```

| Vendor | Template | Baris dihasilkan |
|---|---|---|
| Cisco IOS-XE | `cisco_iosxe.j2` | `router bgp 65101` / ` bgp router-id 10.255.0.11` / ` neighbor 10.0.1.0 remote-as 65000` / ` neighbor 10.0.1.0 description underlay to SPINE1` / ` address-family ipv4 unicast` → ` neighbor 10.0.1.0 activate`; `bgp.networks` → `  network 172.16.4.0 mask 255.255.255.0` (bukan CIDR) (catatan: `evpn: true` **tidak** dibaca — gap, lihat README §3) |
| Cisco IOS-XR | `cisco_iosxr.j2` | `router bgp 65101` / ` bgp router-id 10.255.0.11` / ` address-family ipv4 unicast` / ` neighbor 10.0.1.0` → `  remote-as 65000` / `  description underlay to SPINE1` / `  address-family ipv4 unicast`; `bgp.networks` → `  network 172.16.4.0/24` (CIDR); neighbor eBGP mendapat `route-policy PASS in/out` |
| Cisco NX-OS | `cisco_nxos.j2` | `feature bgp` / `router bgp 65101` / `  router-id 10.255.0.11` (bukan `bgp router-id`) / `  neighbor 10.0.1.0` → `    remote-as 65000` / `    address-family ipv4 unicast`; `bgp.networks` → `    network 172.16.4.0/24` |
| Junos | `junos.j2` | `set routing-options autonomous-system 65101` / `set routing-options router-id 10.255.0.11` / per remote AS: `set protocols bgp group IBGP type internal` + `local-address <router_id>` (remote_as == asn) atau `group EBGP-<asn> type external` + `peer-as <asn>`; `set protocols bgp group <g> neighbor 10.0.1.0` (+ `description`). `bgp.networks` -> `policy-options policy-statement NETGEO-NETWORKS ... route-filter <net> exact` + `export NETGEO-NETWORKS` pada tiap group |
| Arista EOS | `arista_eos.j2` L27-45 | `router bgp 65101` / `   router-id 10.255.0.11` / `   neighbor 10.0.1.0 remote-as 65000` / `   neighbor 10.0.1.0 send-community extended` (krn `evpn: true`) / blok `address-family evpn` → `      neighbor 10.0.1.0 activate` |
| MikroTik RouterOS 7 | `mikrotik_routeros.j2` | RouterOS >=7.20 only (instance explicit): `/routing bgp instance add name=default as=65101 router-id=10.255.0.11` first, then `/routing bgp connection add name=peer-1 instance=default remote.address=10.0.1.0 remote.as=65000 local.role=ebgp` (`local.role` is mandatory; `ibgp` when `remote_as` == `asn`). `bgp.networks` -> `/ip firewall address-list add list=bgp-networks address=...` + `output.network=bgp-networks` on each connection. `description` -> `comment=` |
| VyOS 1.5 | `vyos.j2` | `set protocols bgp system-as '65101'` / `set protocols bgp parameters router-id '10.255.0.11'` / `set protocols bgp neighbor 10.0.1.0 remote-as '65000'` + `... address-family ipv4-unicast` (wajib agar rute dipertukarkan) + `description`; `bgp.networks` -> `set protocols bgp address-family ipv4-unicast network` |
| FRRouting | `frr.j2` L23-38 | `router bgp 65101` / ` bgp router-id 10.255.0.11` / ` neighbor 10.0.1.0 remote-as 65000` / ` address-family ipv4 unicast` → `  neighbor 10.0.1.0 activate` |
| ForgeOS (native) | `forgeos.j2` L24-34 | `bgp:` → `    asn: 65101` / `    router_id: 10.255.0.11` / `    neighbors:` → `      - peer: 10.0.1.0` / `        remote_as: 65000` |

**Insight**: field `evpn: true` pada neighbor **hanya** punya efek di `arista_eos.j2` saat ini —
ini contoh nyata bahwa satu field intent bisa "tidak relevan" untuk sebagian vendor (Cisco IOS-XE/XR/NX-OS
tidak punya address-family EVPN di template ini) tanpa membuat compile gagal — field
yang tidak dibaca template tertentu cukup diabaikan, bukan error.

---

## Studi Kasus 2 — Field EVPN VNI

**Intent (potongan dari `leaf-evpn-vxlan.yaml`):**
```yaml
evpn:
  vnis:
    - vlan: 10
      vni: 10010
    - vlan: 20
      vni: 10020
```

| Vendor | Template | Hasil |
|---|---|---|
| Arista EOS | `arista_eos.j2` | `interface Vxlan1` / `   vxlan source-interface Loopback0` / `   vxlan udp-port 4789` / `   vxlan vlan 10 vni 10010` / `   vxlan vlan 20 vni 10020` — render **lengkap**, masih vendor dengan detail data-plane VNI paling eksplisit |
| MikroTik RouterOS | `mikrotik_routeros.j2` | `/interface vxlan add name=vxlan10010 vni=10010 interface=bridge` / `/interface bridge port add bridge=bridge interface=vxlan10010 pvid=10` (diulang per VNI) |
| VyOS | `vyos.j2` | `set interfaces vxlan vxlan0 source-interface 'lo'` / `set interfaces vxlan vxlan0 vni-to-vlan vni 10010 vlan 10` (diulang per VNI) |
| FRRouting | `frr.j2` | `address-family l2vpn evpn` → `  neighbor ... activate` (per neighbor `evpn: true`) → `  advertise-all-vni` — **hanya level BGP control-plane**; data-plane VXLAN (`ip link add vxlan...`) tetap di luar `frr.conf`, jadi tidak direpresentasikan di output ini |
| ForgeOS (native) | `forgeos.j2` | `overlay:` → `  evpn_vxlan:` → `    vnis: 2` — render **ringkas** (hanya jumlah VNI, bukan daftar detail — representasi native ForgeOS yang sengaja disederhanakan sbg "echo" intent, bukan CLI siap-pakai) |
| Cisco IOS-XE / IOS-XR / NX-OS / Junos | — | **Tidak ada output** — EVPN asli NX-OS/Junos punya model config signifikan berbeda; template NX-OS sudah terpisah (Slice 1.3) tetapi blok `nv overlay`/`evpn` belum ditulis (roadmap Fase 3, lihat `NEEDS.md`) |

**Insight**: setelah update 2026-06-24, EVPN-VXLAN punya representasi nyata di 5 dari 7 vendor.
Gap yang tersisa di Cisco IOS/Junos bukan "belum sempat", tapi keputusan sengaja menghindari
config yang setengah-jadi/menyesatkan — `nv overlay`/`instance-type evpn` butuh struktur context
berbeda dari yang dipakai `cisco_*.j2`/`junos.j2` saat ini. Operator tetap harus
mengecek tabel cakupan `../../README.md` §3 sebelum mengandalkan compile ke vendor tertentu.

---

## Studi Kasus 3 — Field VRF (MPLS L3VPN)

**Intent (potongan dari `pe-router-bgp-ospf.yaml`):**
```yaml
vrfs:
  - name: CUST-A
    rd: "65000:100"
    import: ["65000:100"]
    export: ["65000:100"]
```

| Vendor | Template | Hasil |
|---|---|---|
| Cisco IOS-XE | `cisco_iosxe.j2` | `vrf definition CUST-A` / ` rd 65000:100` / ` address-family ipv4` / `  route-target import 65000:100` / `  route-target export 65000:100` / ` exit-address-family` (+ `vrf forwarding CUST-A` di interface jika `vrfs[].interfaces` diisi) |
| Cisco IOS-XR | `cisco_iosxr.j2` | `vrf CUST-A` / ` address-family ipv4 unicast` / `  import route-target` → `   65000:100` / `  export route-target` → `   65000:100`; RD di `router bgp 65000` → ` vrf CUST-A` → `  rd 65000:100` |
| Cisco NX-OS | `cisco_nxos.j2` | `vrf context CUST-A` / `  rd 65000:100` / `  address-family ipv4 unicast` / `    route-target import 65000:100` / `    route-target export 65000:100` (+ `vrf member CUST-A` di interface) |
| Junos | `junos.j2` | `set routing-instances CUST-A instance-type vrf` / `route-distinguisher 65000:100` / `vrf-target target:65000:100` (satu RT per arah; import/export berbeda -> `vrf-target import|export target:..`; lebih dari satu RT -> policy `vrf-import`/`vrf-export` + `policy-options community`) / `interface <if>.0` per `vrfs[].interfaces`; `static_routes[].vrf` -> `set routing-instances CUST-A routing-options static route ...` |
| Arista EOS | `arista_eos.j2` | `vrf instance CUST-A` + `ip routing vrf CUST-A` (top-level; `ip routing` global juga selalu ada) + di dalam `router bgp <asn>`: `   vrf CUST-A` -> `      rd 65000:100` -> `      route-target import evpn 65000:100` / `route-target import vpn-ipv4 65000:100` (simetris utk export); interface: `vrf CUST-A` sebelum `ip address`; `static_routes[].vrf` -> `ip route vrf CUST-A ...` |
| MikroTik RouterOS 7 | `mikrotik_routeros.j2` | `/ip vrf add name=CUST-A interfaces=<vrfs[].interfaces>` (mandatory: a VRF without `interfaces` is skipped with a `#` comment) / `/routing bgp vpn add name=vpn-CUST-A vrf=CUST-A route-distinguisher=65000:100 label-allocation-policy=per-vrf import.route-targets=65000:100 export.route-targets=65000:100` (with `instance=default`; only rendered when `bgp` is present). RD/RT no longer live in `/ip vrf` or `/routing bgp vrf-*-rt` |
| VyOS 1.5 | `vyos.j2` | `set vrf name CUST-A table 101` / (bila `bgp` ada) `set vrf name CUST-A protocols bgp address-family ipv4-unicast rd vpn export '65000:100'` / `route-target vpn import '65000:100'` / `route-target vpn export ...` / `import vpn` / `export vpn` / `label vpn export 'auto'`; `set interfaces ethernet <if> vrf 'CUST-A'`; `static_routes[].vrf` -> `set vrf name CUST-A protocols static route ...` |
| FRRouting | `frr.j2` | `vrf CUST-A` -> ` exit-vrf` + `router bgp <asn> vrf CUST-A` -> ` address-family ipv4 unicast` -> `  label vpn export auto` / `  rd vpn export 65000:100` / `  rt vpn import 65000:100` / `  rt vpn export 65000:100` / `  import vpn` / `  export vpn` (blok per-VRF hanya bila `bgp` terisi); eBGP neighbor -> ` no bgp ebgp-requires-policy`; `static_routes[].vrf` -> `ip route ... vrf CUST-A` |
| ForgeOS (native) | `forgeos.j2` | `vrfs:` → `  - name: CUST-A` → `    rd: 65000:100` → `    import: [65000:100]` → `    export: [65000:100]` — render ringkas, echo langsung dari intent |

---

## Studi Kasus 4 — Field OSPF (lintas SEMUA vendor — fitur paling matang)

**Intent (potongan dari `pe-router-bgp-ospf.yaml`):**
```yaml
ospf:
  process_id: 1
  router_id: "10.255.255.1"
  networks:
    - prefix: "10.0.12.0/30"
      area: 0
```

| Vendor | Template | Hasil |
|---|---|---|
| Cisco IOS-XE | `cisco_iosxe.j2` | `router ospf 1` / ` router-id 10.255.255.1` / ` network 10.0.12.0 0.0.0.3 area 0` (wildcard, bukan CIDR) |
| Cisco IOS-XR | `cisco_iosxr.j2` | `router ospf 1` / ` router-id 10.255.255.1` / ` area 0` / `  interface GigabitEthernet0/0` (interface dipilih dari alamat yang masuk `10.0.12.0/30`) |
| Cisco NX-OS | `cisco_nxos.j2` | `feature ospf` / `router ospf 1` / `  router-id 10.255.255.1`; di interface: `  ip router ospf 1 area 0.0.0.0` |
| Junos | `junos.j2` | `set routing-options router-id 10.255.255.1` (Junos tidak punya `protocols ospf router-id`) / `set protocols ospf area 0.0.0.0 interface <if>.0` per interface yang alamatnya masuk `networks` (loopback `passive`) |
| Arista EOS | `arista_eos.j2` | `router ospf 1` / `   router-id 10.255.255.1` / `   network 10.0.12.0/30 area 0` (host bits dibersihkan) |
| MikroTik RouterOS 7 | `mikrotik_routeros.j2` | `/routing ospf instance add name=default version=2 router-id=10.255.255.1` / `/routing ospf area add name=backbone area-id=0.0.0.0 instance=default` (satu per area unik) / `/routing ospf interface-template add area=backbone networks=10.0.12.0/30` (menu `/routing ospf network` TIDAK ada di v7). Nama area: `area_name` jika diisi, selain itu `backbone` untuk area 0 dan `area<N>` untuk lainnya |
| VyOS | `vyos.j2` | `set protocols ospf parameters router-id '10.255.255.1'` / `set protocols ospf area '0' network '10.0.12.0/30'` |
| FRRouting | `frr.j2` | `router ospf` / ` ospf router-id 10.255.255.1` / ` network 10.0.12.0/30 area 0` |
| ForgeOS (native) | `forgeos.j2` | `routing:` → `  ospf:` → `    router_id: 10.255.255.1` (catatan: `networks` tidak dirender forgeos.j2 — gap minor, native view ini memang dimaksudkan ringkas) |

**Insight**: OSPF adalah fitur paling matang di compiler v0.1 — satu-satunya yang punya representasi
di SEMUA 7 vendor (meski detail seperti nama field area berbeda signifikan: Cisco/FRR/VyOS pakai
angka (NX-OS menyimpannya sebagai dotted `0.0.0.0`), RouterOS pakai nama, Junos pakai konsep interface bukan network-statement). Ini contoh
nyata bahwa "satu intent" tidak selalu berarti "semantik identik" — operator perlu paham idiom
tiap vendor saat menulis `area_name`/`interface` di intent jika target vendornya beragam.

## Ringkasan Tingkat Kematangan Pemetaan (update 2026-06-24, lihat juga `../../README.md` §3)

| Field intent | Vendor dgn render lengkap | Vendor dgn gap (disengaja, vendor-capability) |
|---|---|---|
| `interfaces` (IP/MTU) | Semua 7 | — |
| `ospf` | Semua 7 (semantik beda detail) | `networks` tidak ada di `arista_eos.j2`, `forgeos.j2` |
| `bgp` | Semua 7 | `networks` tidak ada di `junos.j2`, `vyos.j2`; EVPN-AF di `arista_eos.j2`/`vyos.j2`/`frr.j2` |
| `vrfs` | Semua 7 (`arista_eos.j2`, `mikrotik_routeros.j2`, `vyos.j2`, `frr.j2`, `forgeos.j2` ditambahkan) | — |
| `vlans` | `arista_eos.j2`, `mikrotik_routeros.j2`, `vyos.j2`, `forgeos.j2` | `cisco_iosxe.j2`/`cisco_iosxr.j2`/`cisco_nxos.j2`, `junos.j2` (belum perlu), `frr.j2` (VLAN = konsep kernel/bridge, di luar `vtysh`) |
| `evpn` | `arista_eos.j2` (lengkap), `mikrotik_routeros.j2`, `vyos.j2`, `frr.j2` (BGP-level saja), `forgeos.j2` (ringkas) | `cisco_iosxe.j2`/`cisco_iosxr.j2`/`cisco_nxos.j2`, `junos.j2` (EVPN NX-OS/Junos beda model, butuh varian template terpisah — roadmap Fase 3) |
| `fhrp` | `cisco_iosxe.j2`/`cisco_iosxr.j2`/`cisco_nxos.j2`, `junos.j2`, `mikrotik_routeros.j2`, `arista_eos.j2` (native `vrrp`), `vyos.j2` (native `high-availability vrrp`) | `frr.j2` (gap arsitektural disengaja — perlu `keepalived` terpisah, lihat `../../README.md` §3), `forgeos.j2` (gap minor) |
| `static_routes` | `cisco_iosxe.j2`/`cisco_iosxr.j2`/`cisco_nxos.j2`, `junos.j2`, `mikrotik_routeros.j2`, `vyos.j2`, `frr.j2`, `arista_eos.j2` | `forgeos.j2` (gap minor) |
| `isis` | `cisco_iosxe.j2`/`cisco_iosxr.j2`/`cisco_nxos.j2`, `junos.j2`, `arista_eos.j2`, `vyos.j2`, `frr.j2`, `forgeos.j2` | `mikrotik_routeros.j2` (RouterOS tidak punya daemon IS-IS — gap vendor, bukan gap template) |

Sisa baris "gap" di atas adalah keterbatasan vendor/protokol yang nyata (didokumentasikan satu per
satu di `../README.md` §3), bukan baris Jinja yang terlewat — lihat checklist menambah fitur baru
di `../../README.md` §4 jika ada kasus pakai baru yang butuh menutup salah satu gap ini.

## Lihat Juga

- `../schema.md` — definisi skema lengkap tiap field.
- `../examples/` — file intent YAML sumber studi kasus di atas.
- `../../README.md` §3 — tabel cakupan render per vendor (versi ringkas tabel di dokumen ini).
- `../../../network/protocols/scenarios/` — skenario yang melatarbelakangi kebutuhan tiap field.

## Slice 1.5 — field intent tambahan (RouterOS 7 + Huawei VRP)

- `static_routes[].vrf` (opsional, string): route masuk ke VRF itu. RouterOS: `/ip route add dst-address=... gateway=<nh>@<vrf> routing-table=<vrf>`; VRP: `ip route-static vpn-instance <vrf> <net> <mask> <nh>`. Dialek lain belum membacanya. Belum tercatat di `schema.md` (di luar kepemilikan slice ini).
- RouterOS 7 menarget >= 7.20 (default 7.24.5): instance BGP selalu eksplisit; tidak ada cabang pra-7.20. Lint statik: `config-gen/oracles/routeros-7.json` (kualitas lint, bukan bukti perangkat menerima).
- Huawei VRP: OSPF `network <addr> <wildcard>` dikelompokkan per `area`, BGP `network <addr> <mask>`, `ip vpn-instance` memakai `ipv4-family` (RD/VPN-target di dalamnya), `ip binding vpn-instance` sebelum `ip address`, `ip route-static <net> <mask> <nh>`. Sintaks dicocokkan dengan halaman support.huawei.com (AR V300R023 contoh OSPF dasar; panduan NE40E static route; NetEngine 8000 V800R023 BGP/MPLS IP VPN) lewat indeks pencarian — halaman Huawei dirender JS sehingga tidak bisa dibaca langsung.

## Slice 1.4 — Junos 26.2, EOS 4.36, SR OS 26.7, VyOS 1.5, BIRD 3.3, FRR 10.7

- Setiap pernyataan dicocokkan dengan dokumentasi primer; URL yang benar-benar dibaca ada di `targets.yaml` (`doc_urls`) dan di sidecar `.cfg.src` tiap golden. Halaman Junos 26.2 dirender JS: sintaks dicek ke referensi 13.x + halaman cRPD terkini.
- Nama interface TIDAK diterjemahkan antar-vendor (hanya `Loopback<N>`: Junos `lo0`, VyOS `lo`/`dum<N>`, SR OS `system`). Beri node nama native NOS targetnya (ge-0/0/0, eth0, Ethernet1, port SR OS `1/1/1`).
- SR OS: MD-CLI (bukan classic) karena itu mode default dan satu-satunya di node 26.x baru. `port` tidak dibawa intent: dirender hanya bila nama interface sudah berupa port id, selain itu komentar `# no port binding` meminta diisi. Satu RT per arah pada `vrf-target`; `bgp.networks` tidak dirender (butuh prefix-list + export policy).
- BIRD: OSPF per area memakai daftar interface persis (bukan `eth*`), BGP satu protocol per neighbor dengan channel `import all; export all` eksplisit; VRF tidak dirender.
