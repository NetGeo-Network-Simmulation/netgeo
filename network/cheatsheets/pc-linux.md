<!-- nos=linux kind=host wan=eth0 lan=- switch=- -->
# PC virtual Linux

## Alamat dari DHCP

```text dhcp
sudo dhclient -v eth0
ip -4 addr show eth0
sudo dhclient -r eth0
```

## Alamat statis dan gateway

```text static_ip
sudo ip addr add 10.1.0.9/24 dev eth0
sudo ip link set eth0 up
sudo ip route add default via 10.1.0.1
```

## Melihat jaringan

```text look
ip addr show
ip link show
ip route
ip neigh
ifconfig eth0
route -n
arp -n
```

## Uji koneksi

```text check
ping -c 3 10.1.0.1
ping -c 1 -s 1400 10.2.0.9
traceroute 10.2.0.9
tracepath 10.2.0.9
```

## Nama dan DNS

```text name
hostname
cat /etc/hosts
cat /etc/resolv.conf
nslookup web.lab
dig web.lab
```

## Memasang layanan (contoh web server)

```text service
sudo apt update
sudo apt install -y nginx
systemctl status nginx
ss -tln
sudo systemctl stop nginx
sudo systemctl start nginx
```

## Berkas dan sistem

```text files
echo hello > catatan.txt
cat catatan.txt
grep hello catatan.txt
ls -l
uname -a
free -h
df -h
history
```

## Catatan

- Mengubah jaringan butuh `sudo`, sama seperti Linux asli; `sudo -i` untuk masuk sebagai root.
- DHCP jalan bila ada server DHCP di lab, misalnya `ip dhcp pool` di router IOS.
- Setelah `nginx` terpasang, port 80-nya bisa diuji dari PC Windows dengan `Test-NetConnection 10.1.0.9 -Port 80`.
- `ping` tanpa `-c` berhenti sendiri setelah 4 paket.
- Belum ada: `ssh`, `telnet`, `curl`, `tcpdump`, dan `iperf`.
