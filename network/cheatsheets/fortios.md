<!-- nos=firewalls:fortinet-fortigate-120g-utm kind=firewall wan=port1 lan=port2 switch=- -->
# Fortinet FortiOS

`port1` menghadap R2 (10.0.0.0/24), `port2` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
config system global
set hostname R1
end
```

## Alamat IP antarmuka

```text address
config system interface
edit port1
set ip 10.0.0.1 255.255.255.0
set allowaccess ping
next
edit port2
set ip 10.1.0.1 255.255.255.0
set allowaccess ping
next
end
```

## Rute statis

```text static
config router static
edit 1
set dst 10.2.0.0 255.255.255.0
set gateway 10.0.0.2
set device port1
next
end
```

## OSPF area 0

```text ospf
config router ospf
set router-id 1.1.1.1
config area
edit 0.0.0.0
next
end
config network
edit 1
set prefix 10.0.0.0 255.0.0.0
set area 0.0.0.0
next
end
end
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
config router bgp
set as 65001
set router-id 1.1.1.1
config neighbor
edit 10.0.0.2
set remote-as 65002
next
end
config network
edit 1
set prefix 10.1.0.0 255.255.255.0
next
end
end
```

## NAT keluar (source NAT)

```text nat
config router static
edit 1
set gateway 10.0.0.2
set device port1
next
end
config firewall policy
edit 1
set srcintf port2
set dstintf port1
set srcaddr all
set dstaddr all
set action accept
set service ALL
set schedule always
set nat enable
next
end
```

## Memeriksa hasil

```text show
get system status
get system interface
get router info routing-table all
get router info ospf neighbor
show router ospf
show system interface port1
execute ping 10.2.0.9
```

## Catatan

- `next` menyimpan satu entri, `end` keluar dari tabel.
- Policy firewall disimpan dan NAT-nya jalan, tetapi blokir policy belum ditegakkan di simulasi.
