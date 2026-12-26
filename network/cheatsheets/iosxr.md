<!-- nos=iosxr kind=router wan=GigabitEthernet0/0/0/0 lan=GigabitEthernet0/0/0/1 switch=- -->
# Cisco IOS-XR

`GigabitEthernet0/0/0/0` menghadap R2 (10.0.0.0/24), `GigabitEthernet0/0/0/1` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
configure terminal
hostname R1
commit
end
```

## Alamat IP antarmuka

```text address
configure terminal
interface GigabitEthernet0/0/0/0
ipv4 address 10.0.0.1 255.255.255.0
no shutdown
exit
interface GigabitEthernet0/0/0/1
ipv4 address 10.1.0.1 255.255.255.0
no shutdown
commit
end
```

## Rute statis

```text static
configure terminal
router static
address-family ipv4 unicast
10.2.0.0/24 10.0.0.2
commit
end
```

## OSPF area 0

```text ospf
configure terminal
router ospf 1
router-id 1.1.1.1
area 0
interface GigabitEthernet0/0/0/0
exit
interface GigabitEthernet0/0/0/1
commit
end
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
configure terminal
route-policy PASS
pass
end-policy
router bgp 65001
bgp router-id 1.1.1.1
address-family ipv4 unicast
network 10.1.0.0/24
exit
neighbor 10.0.0.2
remote-as 65002
address-family ipv4 unicast
route-policy PASS in
route-policy PASS out
commit
end
```

## Memeriksa hasil

```text show
show ipv4 interface brief
show route
show ospf neighbor
show running-config
ping 10.2.0.9
```

## Catatan

- Tidak ada yang berlaku sebelum `commit`.
- Peer eBGP wajib punya `route-policy` masuk dan keluar.
