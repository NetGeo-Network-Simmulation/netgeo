<!-- nos=routeros kind=router wan=ether1 lan=ether2 switch=- -->
# MikroTik RouterOS 7

`ether1` menghadap R2 (10.0.0.0/24), `ether2` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
/system identity set name=R1
```

## Alamat IP antarmuka

```text address
/ip address add address=10.0.0.1/24 interface=ether1
/ip address add address=10.1.0.1/24 interface=ether2
```

## Rute statis

```text static
/ip route add dst-address=10.2.0.0/24 gateway=10.0.0.2
```

## OSPF area 0

```text ospf
/routing ospf instance add name=main version=2 router-id=1.1.1.1
/routing ospf area add name=backbone area-id=0.0.0.0 instance=main
/routing ospf interface-template add networks=10.0.0.0/8 area=backbone
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
/ip firewall address-list add list=bgp-out address=10.1.0.0/24
/routing bgp connection add name=isp as=65001 router-id=1.1.1.1 remote.address=10.0.0.2 remote.as=65002 local.role=ebgp output.network=bgp-out
```

## NAT keluar (source NAT)

```text nat
/ip firewall nat add chain=srcnat src-address=10.1.0.0/24 out-interface=ether1 action=masquerade
/ip route add dst-address=0.0.0.0/0 gateway=10.0.0.2
```

## Memeriksa hasil

```text show
/ip address print
/ip route print
/routing ospf neighbor print
/interface print
/ip arp print
/export
/ping 10.2.0.9 count=3
```

## Catatan

- Perubahan langsung berlaku, tanpa `commit`.
- `output.network` berisi nama address-list, bukan prefiks.
