# Cheat sheet konsol NetGeo

Satu halaman per NOS. Setiap blok perintah dijalankan otomatis oleh `backend/tests/test_cheatsheets.py` di simulator, jadi semua yang tertulis di sini jalan di NetGeo.

Contoh memakai susunan yang sama:

```text
PC 10.1.0.9 --- (LAN) R1 (WAN) --- R2 --- PC 10.2.0.9
               10.1.0.1  10.0.0.1  10.0.0.2
```

| Halaman | Alamat | Statis | OSPF | BGP | NAT | VLAN | LACP | Gateway cadangan |
|---|---|---|---|---|---|---|---|---|
| [Cisco IOS / IOS-XE](ios.md) | ya | ya | ya | ya | ya | ya | ya | ya |
| [Arista EOS](eos.md) | ya | ya | ya | ya | ya | ya | ya | – |
| [Cisco NX-OS](nxos.md) | ya | ya | ya | ya | ya | ya | ya | ya |
| [Cisco IOS-XR](iosxr.md) | ya | ya | ya | ya | – | – | – | – |
| [Juniper Junos](junos.md) | ya | ya | ya | ya | ya | ya | ya | – |
| [Huawei VRP](vrp.md) | ya | ya | ya | ya | ya | ya | ya | ya |
| [MikroTik RouterOS 7](routeros.md) | ya | ya | ya | ya | ya | – | – | – |
| [FRRouting (vtysh)](frr.md) | ya | ya | ya | ya | – | – | – | – |
| [VyOS](vyos.md) | ya | ya | ya | ya | ya | – | – | – |
| [Fortinet FortiOS](fortios.md) | ya | ya | ya | ya | ya | – | – | – |
| [Palo Alto PAN-OS](panos.md) | ya | ya | ya | ya | ya | – | – | – |
| [Nokia SR OS (MD-CLI)](sros.md) | ya | ya | ya | ya | – | – | – | – |
| [Nokia SR Linux](srl.md) | ya | ya | ya | ya | – | – | – | – |
| [ZTE ZXROS](zte.md) | ya | ya | ya | – | – | – | – | – |
| [PC virtual Linux](pc-linux.md) | ya | gateway saja | – | – | – | – | – | – |
| [PC virtual Windows](pc-windows.md) | ya | gateway saja | – | – | – | – | – | – |

Contoh VLAN dan LACP ditulis untuk switch, jadi nama portnya berbeda dari contoh router di halaman yang sama.

Tanda – berarti belum ada contoh yang teruji di halaman itu, bukan berarti perangkat aslinya tidak bisa.
