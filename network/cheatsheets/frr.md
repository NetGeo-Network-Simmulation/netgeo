<!-- nos=frr kind=router wan=eth0 lan=eth1 switch=- -->
# FRRouting (vtysh)

`eth0` menghadap R2 (10.0.0.0/24), `eth1` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
enable
configure terminal
hostname R1
end
write memory
```

## Alamat IP antarmuka

```text address
enable
configure terminal
interface eth0
ip address 10.0.0.1/24
exit
interface eth1
ip address 10.1.0.1/24
end
```

## Rute statis

```text static
enable
configure terminal
ip route 10.2.0.0/24 10.0.0.2
end
```

## OSPF area 0

```text ospf
enable
configure terminal
router ospf
ospf router-id 1.1.1.1
network 10.0.0.0/8 area 0
end
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
enable
configure terminal
router bgp 65001
bgp router-id 1.1.1.1
no bgp ebgp-requires-policy
neighbor 10.0.0.2 remote-as 65002
address-family ipv4 unicast
network 10.1.0.0/24
end
```

## Memeriksa hasil

```text show
enable
show ip route
show ip ospf neighbor
show interface brief
show running-config
```

## Catatan

- `no bgp ebgp-requires-policy` perlu ada, atau pasang route-map; tanpa itu FRR asli menahan rute eBGP.
