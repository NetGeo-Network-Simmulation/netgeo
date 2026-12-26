<!-- nos=firewalls:paloalto-pa560-ngfw kind=firewall wan=ethernet1/1 lan=ethernet1/2 switch=- -->
# Palo Alto PAN-OS

`ethernet1/1` menghadap R2 (10.0.0.0/24), `ethernet1/2` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
configure
set deviceconfig system hostname R1
commit
exit
```

## Alamat IP antarmuka

```text address
configure
set network interface ethernet ethernet1/1 layer3 ip 10.0.0.1/24
set network interface ethernet ethernet1/2 layer3 ip 10.1.0.1/24
commit
exit
```

## Rute statis

```text static
configure
set network virtual-router default routing-table ip static-route LAN2 destination 10.2.0.0/24 nexthop ip-address 10.0.0.2
commit
exit
```

## OSPF area 0

```text ospf
configure
set network virtual-router default protocol ospf enable yes
set network virtual-router default protocol ospf router-id 1.1.1.1
set network virtual-router default protocol ospf area 0.0.0.0 interface ethernet1/1 enable yes
set network virtual-router default protocol ospf area 0.0.0.0 interface ethernet1/2 enable yes
commit
exit
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
configure
set network virtual-router default protocol bgp enable yes
set network virtual-router default protocol bgp router-id 1.1.1.1
set network virtual-router default protocol bgp local-as 65001
set network virtual-router default protocol bgp peer-group ISP peer R2 peer-as 65002
set network virtual-router default protocol bgp peer-group ISP peer R2 peer-address ip 10.0.0.2
set network virtual-router default protocol bgp redist-rules 10.1.0.0/24 enable yes
commit
exit
```

## NAT keluar (source NAT)

```text nat
configure
set network virtual-router default routing-table ip static-route DEF destination 0.0.0.0/0 nexthop ip-address 10.0.0.2
set zone trust network layer3 ethernet1/2
set zone untrust network layer3 ethernet1/1
set rulebase nat rules SNAT from trust to untrust source 10.1.0.0/24 destination any service any
set rulebase nat rules SNAT source-translation dynamic-ip-and-port interface-address interface ethernet1/1
set rulebase security rules OUT from trust to untrust source any destination any application any service any action allow
commit
exit
```

## Memeriksa hasil

```text show
show system info
show interface all
show routing route
ping host 10.2.0.9
```

## Catatan

- Berlaku setelah `commit`.
- Aturan security disimpan dan NAT-nya jalan, tetapi blokir aturan belum ditegakkan di simulasi.
