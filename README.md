*Bahasa Indonesia | [English](README.en.md)*

<div align="center">

# NetGeo

**Rancang jaringan, uji perilakunya, lalu bangun dengan yakin.**

Lab jaringan open-source yang berjalan sepenuhnya di komputer atau server Anda.

[![CI](https://github.com/NetGeo-Network-Simmulation/netgeo/actions/workflows/backend.yml/badge.svg)](https://github.com/NetGeo-Network-Simmulation/netgeo/actions)
[![Release](https://img.shields.io/github/v/release/NetGeo-Network-Simmulation/netgeo?include_prereleases)](https://github.com/NetGeo-Network-Simmulation/netgeo/releases)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)

<sub><!-- stats:begin -->v1.3.0 | 104 vendor | 172 data perangkat | 267 modul | 168/172 perangkat bermodel | 13 target konfigurasi | 2615 fungsi uji<!-- stats:end --></sub>

</div>

NetGeo dibuat untuk insinyur dan mahasiswa jaringan. Gambar topologinya, konfigurasikan lewat konsol tiap vendor, lalu amati setiap paket bergerak, sebelum satu pun perangkat dibeli atau disentuh.

## Fitur

- **Topologi.** Kanvas untuk menyusun perangkat, kabel, zona, dan catatan, lengkap dengan undo/redo, impor, dan ekspor proyek.
- **Simulasi paket.** VLAN, STP, LACP, OSPF, IS-IS, BGP, MPLS L3VPN, VXLAN/EVPN, NAT, ACL, DHCP, dan IPv6. Hasilnya deterministik: skenario yang sama selalu memberi jawaban yang sama.
- **Konsol 14 NOS.** Cisco IOS, NX-OS, dan IOS-XR, Arista EOS, Juniper Junos, Huawei VRP, MikroTik RouterOS, FortiOS, PAN-OS, Nokia SR OS dan SR Linux, VyOS, FRR, serta ZTE, masing-masing dengan sintaksnya sendiri. Contoh siap pakai ada di [cheat sheet](network/cheatsheets/README.md).
- **PC virtual.** Konsol Linux dan Windows untuk menguji jaringan dari sisi pengguna.
- **Analisis.** Tangkap paket per kabel ke pcapng, putar ulang waktu, dan telusuri alasan di balik setiap keputusan routing.
- **Emulasi.** Jalankan FRR, BIRD, Open vSwitch, atau image milik Anda di container, QEMU, dan Dynamips (Linux, atau Windows dengan WSL 2), serta sambungkan mesin dari VirtualBox Anda.
- **Konfigurasi.** Susun konfigurasi multi-vendor dari satu rancangan, atau impor konfigurasi yang sudah ada.
- **Pembelajaran.** Aktivitas dengan penilaian otomatis dan laporan PDF.

*Physical Plan 3D dan Maps sudah dapat dicoba, tetapi masih disempurnakan.*

## Bukti dalam angka

Seluruh grafik digambar otomatis dari isi repositori ini.

<p align="center">
  <img src=".github/readme/hero.id.svg" alt="NetGeo dalam angka" width="720"><br>
  <img src=".github/readme/history.id.svg" alt="Perkembangan data perangkat dari waktu ke waktu" width="720"><br>
  <img src=".github/readme/nos.id.svg" alt="Kedalaman konsol tiap NOS" width="720"><br>
  <img src=".github/readme/categories.id.svg" alt="Jumlah data perangkat per kategori" width="720"><br>
  <img src=".github/readme/3d.id.svg" alt="Porsi perangkat yang memiliki model 3D" width="720"><br>
  <img src=".github/readme/evidence.id.svg" alt="Porsi fakta perangkat yang sudah dicek ke sumbernya" width="720">
</p>

Ketepatan simulator juga diuji terhadap router sungguhan: topologi yang sama dijalankan di FRR, lalu hasil OSPF dan BGP-nya dibandingkan. Caranya dijelaskan di [ORACLE_HARNESS.md](backend/tests/ORACLE_HARNESS.md).

## Instalasi

### Aplikasi desktop

Unduh berkas sesuai sistem operasi dari halaman [Releases](https://github.com/NetGeo-Network-Simmulation/netgeo/releases).

| Sistem | Berkas | Cara memasang |
|---|---|---|
| Windows 10/11 | `windows_amd64.exe` | Jalankan, lalu ikuti petunjuknya. Tidak perlu hak administrator. |
| Debian, Ubuntu | `linux_amd64.deb` | `sudo apt install ./netgeo_*_linux_amd64.deb` |
| Fedora, RHEL | `linux_amd64.rpm` | `sudo dnf install ./netgeo_*_linux_amd64.rpm` |
| Linux lainnya | `linux_amd64.AppImage` | `chmod +x netgeo_*.AppImage`, lalu jalankan |
| macOS | `macos_arm64.dmg` (Apple Silicon) atau `macos_amd64.dmg` (Intel) | Seret NetGeo ke Applications |

Versi `arm64` untuk Linux dan Windows tersedia di halaman yang sama. Linux membutuhkan glibc 2.35 (amd64) atau 2.39 (arm64).

**Saat pertama dibuka.** Installer belum ditandatangani secara digital, sehingga sistem operasi akan meminta konfirmasi. Di Windows pilih **More info > Run anyway**; di macOS buka **System Settings > Privacy & Security > Open Anyway**. Keaslian berkas dapat dicocokkan dengan `SHA256SUMS` di halaman rilis.

### Sandbox: Linux dan server

Satu skrip memasang dan menjalankan semuanya di dalam container. Python, Node, dan pustaka lain tidak menyentuh sistem Anda. Jika Podman atau Docker belum ada, skrip menawarkan untuk memasang Podman.

```bash
git clone https://github.com/NetGeo-Network-Simmulation/netgeo.git
cd netgeo
./netgeo.sh app       # untuk komputer ini
./netgeo.sh server    # untuk seluruh jaringan, menyala lagi setelah reboot
```

Buka `http://localhost:8090`. Pada pemakaian pertama, skrip menampilkan tautan untuk membuat akun administrator. `./netgeo.sh stop` menghentikannya, dan `./netgeo.sh remove` menghapus semuanya kecuali proyek Anda.

Pemasangan server dengan PostgreSQL dan pembaruan dari dalam aplikasi memakai `install.sh`, dan `install.ps1` di Windows; lihat [panduan instalasi](NetGeo/11_INSTALLATION.md). Peta offline dibahas di [panduan paket](packaging/README.md).

## Batasan

- IS-IS hanya level 2 dengan satu area. OSPFv3 dan BGP untuk IPv6 belum disimulasikan.
- Aturan blokir firewall FortiOS dan PAN-OS disimpan, tetapi belum ditegakkan.
- BGP belum tersedia di konsol ZTE.
- Container dan mesin virtual membutuhkan Linux. Di Windows, NetGeo memakai Linux yang sudah ada di WSL 2 (Settings > Runtime). Belum tersedia di mode sandbox.
- Versi server belum memisahkan data antar-pengguna.

## Kontribusi

Mulai dari [CONTRIBUTING.md](CONTRIBUTING.md) untuk menyiapkan lingkungan pengembangan, dan [dev-docs](dev-docs/ARCHITECTURE.md) untuk memahami arsitekturnya. Laporkan bug atau usulkan ide lewat [Issues](https://github.com/NetGeo-Network-Simmulation/netgeo/issues). Kerentanan keamanan dilaporkan secara privat sesuai [SECURITY.md](SECURITY.md).

## Lisensi

[Apache-2.0](LICENSE). Hak cipta 2026 Muhammad Surya Ragasin dan kontributor NetGeo. Lisensi pihak ketiga tercantum di [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Nama dan merek vendor adalah milik pemiliknya masing-masing; rinciannya ada di [LEGAL.md](LEGAL.md).

**Kebijakan penandatanganan kode (code signing policy):** [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md). Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).
