<!-- nos=linux kind=host wan=eth0 lan=- switch=- -->
# PC virtual Linux

## Alamat, gateway, dan uji koneksi

```text linux
sudo ip addr add 10.1.0.9/24 dev eth0
sudo ip route add default via 10.1.0.1
ip addr show
ip route
ping -c 3 10.1.0.1
ip neigh
traceroute 10.2.0.9
ss -tln
```

## DHCP dan DNS

```text dns
cat /etc/resolv.conf
cat /etc/hosts
hostname
```

## Layanan dan berkas

```text tools
uptime
df -h
ps
systemctl status cron
ls -l /etc
```

## Catatan

- Mengubah jaringan butuh `sudo`, sama seperti Linux asli.
- `sudo dhclient eth0` meminta alamat ke server DHCP di lab.
- Belum ada `ssh`, `curl`, `telnet`, dan `iperf` yang benar-benar tersambung.
