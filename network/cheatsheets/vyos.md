<!-- nos=vyos kind=router wan=eth0 lan=eth1 switch=- -->
# VyOS

`eth0` menghadap R2 (10.0.0.0/24), `eth1` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
configure
set system host-name R1
commit
save
exit
```

## Alamat IP antarmuka

```text address
configure
set interfaces ethernet eth0 address 10.0.0.1/24
set interfaces ethernet eth1 address 10.1.0.1/24
commit
exit
```

## Rute statis

```text static
configure
set protocols static route 10.2.0.0/24 next-hop 10.0.0.2
commit
exit
```

## OSPF area 0

```text ospf
configure
set protocols ospf parameters router-id 1.1.1.1
set protocols ospf area 0 network 10.0.0.0/8
commit
exit
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
configure
set protocols bgp system-as 65001
set protocols bgp parameters router-id 1.1.1.1
set protocols bgp neighbor 10.0.0.2 remote-as 65002
set protocols bgp neighbor 10.0.0.2 address-family ipv4-unicast
set protocols bgp address-family ipv4-unicast network 10.1.0.0/24
commit
exit
```

## NAT keluar (source NAT)

```text nat
configure
set nat source rule 10 outbound-interface name eth0
set nat source rule 10 source address 10.1.0.0/24
set nat source rule 10 translation address masquerade
set protocols static route 0.0.0.0/0 next-hop 10.0.0.2
commit
exit
```

## Memeriksa hasil

```text show
show interfaces
show ip route
show ip ospf neighbor
show configuration commands
ping 10.2.0.9 count 3
```

## Catatan

- Berlaku setelah `commit`, bertahan setelah `save`.
