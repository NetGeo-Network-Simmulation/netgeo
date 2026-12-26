<!-- nos=ios kind=router wan=GigabitEthernet0/0 lan=GigabitEthernet0/1 switch=GigabitEthernet0/1,GigabitEthernet0/2,GigabitEthernet0/3 -->
# Cisco IOS / IOS-XE

`GigabitEthernet0/0` menghadap R2 (10.0.0.0/24), `GigabitEthernet0/1` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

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
interface GigabitEthernet0/0
ip address 10.0.0.1 255.255.255.0
no shutdown
interface GigabitEthernet0/1
ip address 10.1.0.1 255.255.255.0
no shutdown
end
```

## Rute statis

```text static
enable
configure terminal
ip route 10.2.0.0 255.255.255.0 10.0.0.2
end
```

## OSPF area 0

```text ospf
enable
configure terminal
router ospf 1
router-id 1.1.1.1
network 10.0.0.0 0.255.255.255 area 0
end
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
enable
configure terminal
router bgp 65001
bgp router-id 1.1.1.1
neighbor 10.0.0.2 remote-as 65002
network 10.1.0.0 mask 255.255.255.0
end
```

## NAT keluar (source NAT)

```text nat
enable
configure terminal
access-list 1 permit 10.1.0.0 0.0.0.255
interface GigabitEthernet0/1
ip nat inside
interface GigabitEthernet0/0
ip nat outside
exit
ip nat inside source list 1 interface GigabitEthernet0/0 overload
ip route 0.0.0.0 0.0.0.0 10.0.0.2
end
```

## VLAN akses dan trunk

```text vlan
enable
configure terminal
vlan 10
name STAFF
exit
interface GigabitEthernet0/1
switchport mode access
switchport access vlan 10
interface GigabitEthernet0/2
switchport mode access
switchport access vlan 10
interface GigabitEthernet0/3
switchport mode trunk
switchport trunk allowed vlan 10,20
end
```

## Link aggregation (LACP)

```text lag
enable
configure terminal
interface Port-channel1
switchport mode trunk
interface GigabitEthernet0/1
channel-group 1 mode active
interface GigabitEthernet0/2
channel-group 1 mode active
end
```

## Gateway cadangan (VRRP/HSRP)

```text gateway
enable
configure terminal
interface GigabitEthernet0/1
standby version 2
standby 10 ip 10.1.0.254
standby 10 priority 120
standby 10 preempt
end
```

## Memeriksa hasil

```text show
enable
show ip interface brief
show ip route
show ip ospf neighbor
show ip protocols
show arp
show interfaces GigabitEthernet0/0
show running-config
ping 10.2.0.9
```

## Catatan

- Simpan dengan `write memory`; NetGeo juga menyimpan tiap perubahan konsol otomatis.
