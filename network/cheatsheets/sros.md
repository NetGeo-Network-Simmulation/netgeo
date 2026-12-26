<!-- nos=sros kind=router wan=1/1/1 lan=1/1/2 switch=- -->
# Nokia SR OS (MD-CLI)

`1/1/1` menghadap R2 (10.0.0.0/24), `1/1/2` menghadap LAN (10.1.0.0/24). Jalankan **Alamat IP** lebih dulu; blok lain mengandalkannya.

## Masuk, nama perangkat, simpan

```text basics
edit-config private
/configure system name "R1"
commit
quit-config
```

## Alamat IP antarmuka

```text address
edit-config private
/configure router "Base" interface "to-R2" port 1/1/1
/configure router "Base" interface "to-R2" ipv4 primary address 10.0.0.1 prefix-length 24
/configure router "Base" interface "lan" port 1/1/2
/configure router "Base" interface "lan" ipv4 primary address 10.1.0.1 prefix-length 24
commit
quit-config
```

## Rute statis

```text static
edit-config private
/configure router "Base" static-routes route 10.2.0.0/24 route-type unicast next-hop "10.0.0.2" admin-state enable
commit
quit-config
```

## OSPF area 0

```text ospf
edit-config private
/configure router "Base" router-id 1.1.1.1
/configure router "Base" ospf 0 admin-state enable
/configure router "Base" ospf 0 area 0.0.0.0 interface "to-R2"
/configure router "Base" ospf 0 area 0.0.0.0 interface "lan"
commit
quit-config
```

## eBGP (AS 65001 ke AS 65002)

```text bgp
edit-config private
/configure policy-options policy-statement "EXPORT" entry 10 from protocol name [direct]
/configure policy-options policy-statement "EXPORT" entry 10 action action-type accept
/configure router "Base" autonomous-system 65001
/configure router "Base" bgp router-id 1.1.1.1
/configure router "Base" bgp group "ISP" peer-as 65002
/configure router "Base" bgp group "ISP" ebgp-default-reject-policy import false
/configure router "Base" bgp group "ISP" export policy ["EXPORT"]
/configure router "Base" bgp neighbor "10.0.0.2" group "ISP"
commit
quit-config
```

## Memeriksa hasil

```text show
show router interface
show router route-table
show router ospf neighbor
show port
show system information
ping 10.2.0.9
```

## Catatan

- Berlaku setelah `commit`.
- OSPF dan BGP memakai nama interface router (`to-R2`), bukan nomor port.
