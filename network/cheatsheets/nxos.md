<!-- nos=nxos kind=router wan=Ethernet1/1 lan=Ethernet1/2 switch=Ethernet1/1,Ethernet1/2,Ethernet1/3 -->
# Cisco NX-OS

`Ethernet1/1` menghadap R2 (10.0.0.0/24), `Ethernet1/2` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
configure terminal
hostname R1
end
copy running-config startup-config
```

## Alamat IP antarmuka

```text address
configure terminal
interface Ethernet1/1
no switchport
ip address 10.0.0.1/24
no shutdown
interface Ethernet1/2
no switchport
ip address 10.1.0.1/24
no shutdown
end
```

## Rute statis

```text static
configure terminal
ip route 10.2.0.0/24 10.0.0.2
end
```

## OSPF area 0

```text ospf
configure terminal
feature ospf
router ospf 1
router-id 1.1.1.1
exit
interface Ethernet1/1
ip router ospf 1 area 0
interface Ethernet1/2
ip router ospf 1 area 0
end
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
configure terminal
feature bgp
router bgp 65001
router-id 1.1.1.1
address-family ipv4 unicast
network 10.1.0.0/24
exit
neighbor 10.0.0.2
remote-as 65002
address-family ipv4 unicast
end
```

## NAT keluar (source NAT)

```text nat
configure terminal
feature nat
ip access-list IN
permit ip 10.1.0.0/24 any
exit
interface Ethernet1/2
ip nat inside
interface Ethernet1/1
ip nat outside
exit
ip nat inside source list IN interface Ethernet1/1 overload
ip route 0.0.0.0/0 10.0.0.2
end
```

## VLAN akses dan trunk

```text vlan
configure terminal
vlan 10
name STAFF
exit
interface Ethernet1/1
switchport
switchport mode access
switchport access vlan 10
interface Ethernet1/2
switchport
switchport mode access
switchport access vlan 10
interface Ethernet1/3
switchport
switchport mode trunk
switchport trunk allowed vlan 10,20
end
```

## Link aggregation (LACP)

```text lag
configure terminal
feature lacp
interface port-channel1
switchport
switchport mode trunk
interface Ethernet1/1
switchport
channel-group 1 mode active
interface Ethernet1/2
switchport
channel-group 1 mode active
end
```

## Gateway cadangan (VRRP/HSRP)

```text gateway
configure terminal
feature hsrp
interface Ethernet1/2
hsrp version 2
hsrp 10
ip 10.1.0.254
priority 120
preempt
end
```

## Memeriksa hasil

```text show
show ip interface brief
show ip route
show ip ospf neighbors
show interface brief
show running-config
ping 10.2.0.9
```

## Catatan

- Nyalakan fitur dulu (`feature ospf`, `feature bgp`, `feature lacp`); tanpa itu perintahnya ditolak, sama seperti aslinya.
