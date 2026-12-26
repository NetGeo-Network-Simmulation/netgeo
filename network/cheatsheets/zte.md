<!-- nos=zxr-os kind=router wan=gei-0/1/0/1 lan=gei-0/1/0/2 switch=- -->
# ZTE ZXROS

`gei-0/1/0/1` menghadap R2 (10.0.0.0/24), `gei-0/1/0/2` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
enable
configure terminal
hostname R1
end
```

## Alamat IP antarmuka

```text address
enable
configure terminal
interface gei-0/1/0/1
ip address 10.0.0.1 255.255.255.0
exit
interface gei-0/1/0/2
ip address 10.1.0.1 255.255.255.0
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

## Memeriksa hasil

```text show
enable
show ip route
show ip ospf neighbor
show running-config
ping 10.2.0.9
```

## Catatan

- Belum dicocokkan dengan perangkat atau manual ZTE; bentuk perintahnya mengikuti templat NetGeo.
- BGP, NAT, VLAN, dan LAG belum tersedia di konsol ini dan ditolak dengan pesan galat.
