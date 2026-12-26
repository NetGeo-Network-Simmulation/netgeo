<!-- nos=junos kind=router wan=ge-0/0/0 lan=ge-0/0/1 switch=ge-0/0/0,ge-0/0/1,ge-0/0/2 -->
# Juniper Junos

`ge-0/0/0` menghadap R2 (10.0.0.0/24), `ge-0/0/1` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
configure
set system host-name R1
commit
exit
```

## Alamat IP antarmuka

```text address
configure
set interfaces ge-0/0/0 unit 0 family inet address 10.0.0.1/24
set interfaces ge-0/0/1 unit 0 family inet address 10.1.0.1/24
commit
exit
```

## Rute statis

```text static
configure
set routing-options static route 10.2.0.0/24 next-hop 10.0.0.2
commit
exit
```

## OSPF area 0

```text ospf
configure
set routing-options router-id 1.1.1.1
set protocols ospf area 0 interface ge-0/0/0.0
set protocols ospf area 0 interface ge-0/0/1.0
commit
exit
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
configure
set routing-options router-id 1.1.1.1
set routing-options autonomous-system 65001
set policy-options policy-statement EXPORT term 1 from protocol direct
set policy-options policy-statement EXPORT term 1 then accept
set protocols bgp group ISP type external
set protocols bgp group ISP peer-as 65002
set protocols bgp group ISP neighbor 10.0.0.2
set protocols bgp group ISP export EXPORT
commit
exit
```

## NAT keluar (source NAT)

```text nat
configure
set security zones security-zone trust interfaces ge-0/0/1.0
set security zones security-zone untrust interfaces ge-0/0/0.0
set security nat source rule-set OUT from zone trust
set security nat source rule-set OUT to zone untrust
set security nat source rule-set OUT rule 1 match source-address 10.1.0.0/24
set security nat source rule-set OUT rule 1 then source-nat interface
set routing-options static route 0.0.0.0/0 next-hop 10.0.0.2
commit
exit
```

## VLAN akses dan trunk

```text vlan
configure
set vlans staff vlan-id 10
set interfaces ge-0/0/0 unit 0 family ethernet-switching interface-mode access
set interfaces ge-0/0/0 unit 0 family ethernet-switching vlan members staff
set interfaces ge-0/0/1 unit 0 family ethernet-switching interface-mode access
set interfaces ge-0/0/1 unit 0 family ethernet-switching vlan members staff
set interfaces ge-0/0/2 unit 0 family ethernet-switching interface-mode trunk
set interfaces ge-0/0/2 unit 0 family ethernet-switching vlan members all
commit
exit
```

## Link aggregation (LACP)

```text lag
configure
set chassis aggregated-devices ethernet device-count 1
set interfaces ge-0/0/0 ether-options 802.3ad ae0
set interfaces ge-0/0/1 ether-options 802.3ad ae0
set interfaces ae0 aggregated-ether-options lacp active
set interfaces ae0 unit 0 family ethernet-switching interface-mode trunk
set interfaces ae0 unit 0 family ethernet-switching vlan members all
commit
exit
```

## Memeriksa hasil

```text show
show interfaces terse
show route
show ospf neighbor
show arp
show configuration
ping 10.2.0.9 count 3
```

## Catatan

- Perubahan berlaku setelah `commit`; `show | compare` menampilkan bedanya dan `rollback 0` membatalkannya.
- NAT memakai sintaks SRX (zone).
