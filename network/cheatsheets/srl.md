<!-- nos=srl kind=router wan=ethernet-1/1 lan=ethernet-1/2 switch=- -->
# Nokia SR Linux

`ethernet-1/1` menghadap R2 (10.0.0.0/24), `ethernet-1/2` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
enter candidate
set / system name host-name R1
commit now
```

## Alamat IP antarmuka

```text address
enter candidate
set / interface ethernet-1/1 admin-state enable
set / interface ethernet-1/1 subinterface 0 ipv4 address 10.0.0.1/24
set / interface ethernet-1/2 admin-state enable
set / interface ethernet-1/2 subinterface 0 ipv4 address 10.1.0.1/24
set / network-instance default interface ethernet-1/1.0
set / network-instance default interface ethernet-1/2.0
commit now
```

## Rute statis

```text static
enter candidate
set / network-instance default next-hop-groups group TO-R2 nexthop 1 ip-address 10.0.0.2
set / network-instance default static-routes route 10.2.0.0/24 next-hop-group TO-R2
commit now
```

## OSPF area 0

```text ospf
enter candidate
set / network-instance default protocols ospf instance main version ospf-v2
set / network-instance default protocols ospf instance main router-id 1.1.1.1
set / network-instance default protocols ospf instance main admin-state enable
set / network-instance default protocols ospf instance main area 0.0.0.0 interface ethernet-1/1.0
set / network-instance default protocols ospf instance main area 0.0.0.0 interface ethernet-1/2.0
commit now
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
enter candidate
set / routing-policy policy ALL default-action policy-result accept
set / network-instance default protocols bgp autonomous-system 65001
set / network-instance default protocols bgp router-id 1.1.1.1
set / network-instance default protocols bgp afi-safi ipv4-unicast admin-state enable
set / network-instance default protocols bgp group ISP peer-as 65002
set / network-instance default protocols bgp group ISP export-policy [ ALL ]
set / network-instance default protocols bgp group ISP import-policy [ ALL ]
set / network-instance default protocols bgp neighbor 10.0.0.2 peer-group ISP
commit now
```

## Memeriksa hasil

```text show
show interface
show network-instance default route-table
show network-instance default protocols ospf neighbor
show version
info
ping 10.2.0.9 network-instance default
```

## Catatan

- Berlaku setelah `commit now`; `discard now` membatalkan.
- Hanya OSPFv2 dan BGP IPv4 di `network-instance default` yang disimulasikan.
