<!-- nos=vrp kind=router wan=GigabitEthernet0/0/0 lan=GigabitEthernet0/0/1 switch=GigabitEthernet0/0/1,GigabitEthernet0/0/2,GigabitEthernet0/0/3 -->
# Huawei VRP

`GigabitEthernet0/0/0` menghadap R2 (10.0.0.0/24), `GigabitEthernet0/0/1` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
system-view
sysname R1
return
save
y
```

## Alamat IP antarmuka

```text address
system-view
interface GigabitEthernet0/0/0
ip address 10.0.0.1 24
quit
interface GigabitEthernet0/0/1
ip address 10.1.0.1 24
return
```

## Rute statis

```text static
system-view
ip route-static 10.2.0.0 24 10.0.0.2
return
```

## OSPF area 0

```text ospf
system-view
ospf 1 router-id 1.1.1.1
area 0
network 10.0.0.0 0.255.255.255
return
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
system-view
bgp 65001
router-id 1.1.1.1
peer 10.0.0.2 as-number 65002
ipv4-family unicast
network 10.1.0.0 24
return
```

## NAT keluar (source NAT)

```text nat
system-view
acl number 2000
rule 5 permit source 10.1.0.0 0.0.0.255
quit
interface GigabitEthernet0/0/0
nat outbound 2000
quit
ip route-static 0.0.0.0 0 10.0.0.2
return
```

## VLAN akses dan trunk

```text vlan
system-view
vlan batch 10 20
interface GigabitEthernet0/0/1
port link-type access
port default vlan 10
quit
interface GigabitEthernet0/0/2
port link-type access
port default vlan 10
quit
interface GigabitEthernet0/0/3
port link-type trunk
port trunk allow-pass vlan 10 20
return
```

## Link aggregation (LACP)

```text lag
system-view
interface Eth-Trunk1
mode lacp
port link-type trunk
port trunk allow-pass vlan all
quit
interface GigabitEthernet0/0/1
eth-trunk 1
quit
interface GigabitEthernet0/0/2
eth-trunk 1
return
```

## Gateway cadangan (VRRP/HSRP)

```text gateway
system-view
interface GigabitEthernet0/0/1
vrrp vrid 10 virtual-ip 10.1.0.254
vrrp vrid 10 priority 120
return
```

## Memeriksa hasil

```text show
display ip interface brief
display ip routing-table
display ospf peer
display arp
display current-configuration
ping 10.2.0.9
```

## Catatan

- `undo` membatalkan sebuah perintah; `return` kembali ke user view.
