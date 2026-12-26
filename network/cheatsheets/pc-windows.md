<!-- nos=windows kind=host wan=eth0 lan=- switch=- -->
# PC virtual Windows

## Alamat dari DHCP

```text dhcp
ipconfig /renew
ipconfig /all
ipconfig /release
```

## Alamat statis dan gateway

```text static_ip
netsh interface ip set address "Ethernet" static 10.1.0.9 255.255.255.0 10.1.0.1
netsh interface ip set dns "Ethernet" static 10.1.0.1
```

## Melihat jaringan

```text look
ipconfig
netsh interface show interface
netsh interface ip show config
route print
arp -a
getmac
netstat -an
```

## Uji koneksi

```text check
ping 10.1.0.1
ping -n 2 -l 1000 10.2.0.9
tracert 10.2.0.9
```

## Nama dan DNS

```text name
hostname
nslookup web.lab
ipconfig /flushdns
```

## PowerShell

```text powershell
powershell
Get-NetIPAddress
Get-NetAdapter
Test-NetConnection 10.2.0.9
Test-NetConnection 10.2.0.9 -Port 80
Get-Date
exit
```

## Berkas dan sistem

```text files
echo hello > catatan.txt
type catatan.txt
dir
mkdir data
systeminfo
tasklist
ver
```

## Catatan

- Kembali ke DHCP: `netsh interface ip set address "Ethernet" dhcp`.
- Kartu jaringan kedua bernama `Ethernet 2`, dan seterusnya sesuai urutan port.
- `ping -t` berhenti sendiri setelah 4 paket.
- Belum ada: `ssh`, `telnet`, `curl`, browser, dan cmdlet lain seperti `Get-NetRoute`.
