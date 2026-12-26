<!-- nos=windows kind=host wan=eth0 lan=- switch=- -->
# PC virtual Windows

## Alamat, gateway, dan uji koneksi

```text linux
netsh interface ip set address "Ethernet" static 10.1.0.9 255.255.255.0 10.1.0.1
ipconfig
ipconfig /all
ping 10.1.0.1
arp -a
route print
tracert 10.2.0.9
```

## DHCP dan DNS

```text dns
hostname
getmac
netstat -an
```

## Layanan dan berkas

```text tools
systeminfo
tasklist
dir C:\
```

## PowerShell

```text powershell
powershell
Get-NetIPAddress
Get-NetAdapter
Test-NetConnection 10.2.0.9
exit
```

## Catatan

- `ipconfig /renew` meminta alamat ke server DHCP di lab.
- Belum ada SSH, browser, dan `curl` yang benar-benar tersambung.
