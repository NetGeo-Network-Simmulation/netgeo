<!-- nos=eos kind=router wan=Ethernet1 lan=Ethernet2 switch=Ethernet1,Ethernet2,Ethernet3 -->
# Arista EOS

`Ethernet1` menghadap R2 (10.0.0.0/24), `Ethernet2` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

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
ip routing
interface Ethernet1
no switchport
ip address 10.0.0.1/24
interface Ethernet2
no switchport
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
router ospf 1
router-id 1.1.1.1
network 10.0.0.0/8 area 0
end
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
enable
configure terminal
router bgp 65001
router-id 1.1.1.1
neighbor 10.0.0.2 remote-as 65002
network 10.1.0.0/24
end
```

## NAT keluar (source NAT)

```text nat
enable
configure terminal
ip access-list IN
permit ip 10.1.0.0/24 any
exit
interface Ethernet1
ip nat source dynamic access-list IN overload
exit
ip route 0.0.0.0/0 10.0.0.2
end
```

## VLAN akses dan trunk

```text vlan
enable
configure terminal
vlan 10
name STAFF
exit
interface Ethernet1
switchport mode access
switchport access vlan 10
interface Ethernet2
switchport mode access
switchport access vlan 10
interface Ethernet3
switchport mode trunk
switchport trunk allowed vlan 10,20
end
```

## Link aggregation (LACP)

```text lag
enable
configure terminal
interface Port-Channel1
switchport mode trunk
interface Ethernet1
channel-group 1 mode active
interface Ethernet2
channel-group 1 mode active
end
```

## Memeriksa hasil

```text show
enable
show ip interface brief
show ip route
show ip ospf neighbor
show ip bgp summary
show interfaces status
show running-config
ping 10.2.0.9
```

## Catatan

- Port EOS adalah switchport; `no switchport` wajib sebelum memberi alamat IP.
- `ip routing` harus aktif supaya perangkat meneruskan paket.
