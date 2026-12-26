*Bahasa Indonesia | [English](README.en.md)*

<div align="center">

# NetGeo

**Lab open-source untuk simulasi dan emulasi jaringan.**

Gambar jaringan, rusak-kan, perbaiki, lalu lihat dalam 3D dan di peta, semuanya di satu workspace self-hosted.

[![CI](https://github.com/NetGeo-Network-Simmulation/netgeo/actions/workflows/backend.yml/badge.svg)](https://github.com/NetGeo-Network-Simmulation/netgeo/actions)
[![Release](https://img.shields.io/github/v/release/NetGeo-Network-Simmulation/netgeo?include_prereleases)](https://github.com/NetGeo-Network-Simmulation/netgeo/releases)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)
![Python](https://img.shields.io/badge/python-3.12+-blue)
![React](https://img.shields.io/badge/react-18-61dafb)

<sub><!-- stats:begin -->v1.3.0 | 104 vendor | 172 data perangkat | 266 modul | 168/172 perangkat bermodel | 13 target konfigurasi | 2534 fungsi uji<!-- stats:end --></sub>

</div>

## NetGeo dalam angka

<p align="center"><img src=".github/readme/hero.id.svg" alt="NetGeo dalam angka" width="720"></p>

## Perkembangan dari waktu ke waktu

<p align="center"><img src=".github/readme/history.id.svg" alt="Perkembangan dari waktu ke waktu: data perangkat dari waktu ke waktu" width="720"></p>

<sub>Cuplikan mingguan dari riwayat git (jalankan ulang `python3 scripts/gen_readme_stats.py` untuk menyegarkan); CI menggambar ulang semua grafik dari riwayat tersimpan sehingga tidak ada yang melenceng dari datanya.</sub>

<!-- TODO(screenshot): gambar hero, mis. .github/assets/hero.png - kanvas topologi + peta + rak 3D dalam satu tampilan.
     Jangan merujuk ke docs/ (lokal-only). Tambahkan file-nya, lalu ganti komentar ini dengan tag <img>. -->

---

## Apa ini, dalam 30 detik

NetGeo untuk **insinyur dan mahasiswa jaringan yang merancang jaringan wireless, backbone, dan datacenter**
dan ingin memeriksa desainnya sebelum menyentuh perangkat. Kamu menggambar topologi (atau mengimpor config
perangkat asli), lalu mengerjakannya dari empat sisi dalam satu aplikasi:

1. **Simulasi** - netstack deterministik level paket (VLAN, STP, OSPF, IS-IS, BGP, MPLS, VXLAN/EVPN, NAT, ACL,
   QoS...) lengkap dengan capture paket dan konsol per perangkat. Tanya "apakah A bisa menjangkau B?" dan
   dapat keputusan routing-nya sebagai bukti.
2. **Emulasi** - jalankan software routing nyata (FRR, BIRD, Open vSwitch, plus VyOS dan Nokia SR Linux dari
   image yang kamu bangun atau sediakan) di container Podman rootless, lalu bandingkan dengan simulator.
3. **Rencana jaringan fisik** - rak, daya, anggaran fiber, dan model 3D perangkat dari pustaka data perangkat.
4. **Rencana di peta** - site, link RF dan coverage, profil elevasi, basemap offline (GIS).

NetGeo juga men-generate config multi-vendor dari satu intent, mengimpor config ke "digital twin", dan punya
fitur lab/penilaian untuk pengajaran. Kanal rilis: **beta**.

*Screenshot sedang disiapkan.*

---

## Baru di v1.3

- **Konsol per vendor:** Cisco IOS, NX-OS, IOS-XR, Arista, Juniper, Huawei, ZTE, Nokia, MikroTik, FRR, FortiOS, PAN-OS, dan VyOS, masing-masing dengan sintaksnya sendiri. Perubahan di konsol langsung mengubah simulasi, termasuk failover rute statis cadangan. Konsol bisa dilepas ke jendela sendiri (pop-out). Konfigurasi konsol kini tersimpan, dan **Generate config** sudah memuat IP, OSPF (termasuk antarmuka passive), dan gateway host.
- **Ikon perangkat gambar-tangan** dan **kabel ortogonal atau melengkung** yang dibedakan lewat pola garis, jadi tetap terbaca tanpa bergantung warna.
- **UI monokrom** yang tenang: aksen warna hanya untuk tombol utama dan item terpilih. Ada **loader pensil** saat startup dan **ikon aplikasi terang** yang baru.
- **Kanvas:** zona persegi atau elips, label teks, undo/redo, dan properti link yang bisa diubah dari Inspector.
- **Awan internet:** node Cloud bisa memakai internet simulasi dengan situs yang kamu tentukan. Di Linux tersedia juga VM (QEMU) dengan image milikmu sendiri.
- **Jendela Windows** kini program Rust kecil di atas WebView2, jadi installernya jauh lebih ringan. **Jendela native** tidak lagi crash saat ditutup.
- **3D lebih jujur:** perangkat unggulan yang sudah diverifikasi ditandai **Verified**; model lain diberi label netral **Preview model**.
- Mesin disiapkan untuk kernel yang lebih cepat dan cangkang desktop di masa depan.

## Pustaka, cakupan, dan bukti

Grafik gambar-tangan pustaka perangkat, dibuat oleh [`scripts/gen_readme_stats.py`](scripts/gen_readme_stats.py) dari pack perangkat, bundle, registry NOS, dan suite uji.

<p align="center">
  <img src=".github/readme/categories.id.svg" alt="Diagram batang data perangkat per kategori" width="720"><br>
  <img src=".github/readme/3d.id.svg" alt="Donat: porsi data perangkat yang sudah punya model 3D" width="720"><br>
  <img src=".github/readme/evidence.id.svg" alt="Grid waffle: porsi fakta perangkat yang dicek ke sumber (V) dan yang masih UNVERIFIED" width="720"><br>
  <img src=".github/readme/nos.id.svg" alt="Diagram titik-dan-batang: seberapa dalam konsol NOS tiap vendor" width="720">
</p>

---

## Fitur yang sudah ada

Hanya yang sudah ada kode dan tesnya di repo ini.

- **Simulasi jaringan deterministik:** MAC learning, VLAN, RSTP, LACP/LAG, VRRP, OSPF (multi-area, DR/BDR, eksternal), IS-IS (DIS), BGP (FSM, best-path, kebijakan), MPLS L3VPN, VXLAN/EVPN, Segment Routing tanpa LDP, NAT44/NAT64/NPTv6/DNS64, ACL dan ECMP IPv6, fragmentasi IPv4, state machine TCP, QoS shaping, DHCP, ARP aging.
- **Replay dan debugging:** mesin waktu (seek), antrean event, capture paket per link (pcapng + filter).
- **Emulasi NOS nyata:** FRR, BIRD, Open vSwitch, dan SR Linux (bring-your-own-image) di Podman rootless, dengan kuota node dan anggaran RAM host; dibandingkan dengan simulator lewat tes oracle (FRR, Batfish).
- **Config multi-vendor:** generator dari satu intent, impor config, diff, ekspor; digital twin (impor, drift, inferensi link).
- **Rencana fisik:** physical plant 2.5D, rak 3D dengan modul/PSU/hot-swap, auto-rack, jenis kabel straight/crossover dengan auto-MDIX, anggaran daya dan panas, graf daya PLN-ATS-UPS-PDU-PSU dengan simulasi gagal (N/N+1/2N), panel-state 3D (LED dan tombol), rak APC dan Rittal.
- **Rencana RF dan peta:** FSPL, Okumura-Hata, COST-231, P.1546-lite, rain fade P.838, PtP/PtMP, raster coverage, profil elevasi/LOS/Fresnel, peta offline MBTiles vektor.
- **Pendidikan:** aktivitas dengan penilaian otomatis, penulis dan mode siswa, laporan PDF/HTML, skenario injeksi kegagalan.
- **Pustaka perangkat:** 103 vendor, 170 data perangkat, 266 modul, bundle `.ngpack` yang bisa dipasang dan dilepas (angka terkini di grafik di atas).
- **Distribusi:** jendela native (AppImage, .deb, .rpm, .tar.gz, .exe, .dmg), mode headless, updater dengan pin tag, hardening keamanan (auth, SSRF, batas ukuran body).

Batasan yang diketahui ada [di bawah](#batasan-yang-diketahui).

---

## Arsitektur sekilas

```
 Browser atau jendela native         React 18 + TypeScript, Vite, React Flow, MapLibre GL, three.js
            |  REST + WebSocket
 Backend FastAPI (backend/app)       API, auth, service, penyimpanan proyek (PostgreSQL di Docker)
            |
   +--------+-------------------+------------------------------+
   |                            |                              |
 engine/netstack              engine/emulation              config-gen
 simulator paket              container NOS yang            template Jinja2:
 deterministik (Python)       dikelola Podman (FRR, BIRD..) satu intent -> banyak config NOS

 network/devices   device pack (JSON + model GLB dari Blender), bundle .ngpack yang bisa dicopot
```

Cheat sheet konsol per NOS, tiap perintahnya diuji: [network/cheatsheets/](network/cheatsheets/README.md).

Dokumentasi pengembang: [dev-docs/](dev-docs/) ([arsitektur](dev-docs/ARCHITECTURE.md), [panduan engine](dev-docs/ENGINE-GUIDE.md),
[panduan frontend](dev-docs/FRONTEND-GUIDE.md), [pengujian](dev-docs/TESTING.md)).

---

## Cara pasang

NetGeo hadir dalam lima bentuk. Di Linux unduhannya besar dengan sengaja: jendela native-nya membawa runtime Qt sendiri. Di Windows jendelanya program Rust kecil di atas WebView2 bawaan sistem.

| # | Bentuk | Frontend | Backend | Peta | Status |
|---|---|---|---|---|---|
| 1 | Native, offline penuh | jendela native | lokal | tile open-source | **siap dengan file MBTiles lokal**; tanpa file itu hanya basemap yang jatuh ke online |
| 2 | Native + Google Maps | jendela native | lokal | Google Maps API | **belum dibangun** |
| 3 | Native + backend remote | jendela native | server kamu | online | **siap** - pilih server di `Settings -> Runtime` |
| 4 | Headless | browser | lokal | online atau lokal | **jalan hari ini** - `--no-window` |
| 5 | Online penuh | browser | server kamu | online | **jalan hari ini** - instalasi Docker di bawah |

**Unduh rilis (tercepat).** Ambil dari [Releases](https://github.com/NetGeo-Network-Simmulation/netgeo/releases/latest) (versi `1.3.0`):

| Platform | Arsitektur | Berkas |
|---|---|---|
| Linux | amd64 | `netgeo_1.3.0_linux_amd64.deb` / `.rpm` / `.AppImage` / `.tar.gz` |
| Linux | arm64 | `netgeo_1.3.0_linux_arm64.deb` / `.rpm` / `.AppImage` / `.tar.gz` |
| Windows | x64 | `netgeo_1.3.0_windows_amd64.exe` |
| Windows | arm64 (eksperimental) | `netgeo_1.3.0_windows_arm64.exe` |
| macOS | Apple Silicon | `netgeo_1.3.0_macos_arm64.dmg` |
| macOS | Intel | `netgeo_1.3.0_macos_amd64.dmg` |

Verifikasi integritas: unduh `SHA256SUMS` dari rilis yang sama, lalu jalankan `sha256sum -c SHA256SUMS --ignore-missing` (macOS: `shasum -a 256 -c SHA256SUMS`; Windows PowerShell: `Get-FileHash <berkas>` dan cocokkan barisnya).

Catatan jujur:
- **macOS belum ditandatangani/dinotarisasi.** Saat pertama dibuka: klik-kanan aplikasi > **Open** > Open (atau System Settings > Privacy & Security > Open Anyway).
- **Windows arm64 eksperimental:** build-nya tidak menahan rilis dan belum diverifikasi di perangkat asli.
- **Linux arm64 butuh glibc 2.39+** (mis. Ubuntu 24.04+); Linux amd64 butuh glibc 2.35+.

Panduan singkat per OS:
- **Debian/Ubuntu:** `sudo apt install ./netgeo_1.3.0_linux_amd64.deb`
- **Fedora/RHEL:** `sudo dnf install ./netgeo_1.3.0_linux_amd64.rpm`
- **Distro lain:** `chmod +x netgeo_1.3.0_linux_amd64.AppImage && ./netgeo_1.3.0_linux_amd64.AppImage`
- **Windows:** jalankan `.exe`, ikuti wizard.
- **macOS:** buka `.dmg`, seret NetGeo ke Applications, buka pertama kali lewat klik-kanan > Open.

**Docker / server (bentuk 5).** Butuh Git, Docker + Compose, dan port **8090** yang bebas (ubah dengan `HTTP_PORT`).

```bash
curl -fsSL https://raw.githubusercontent.com/NetGeo-Network-Simmulation/netgeo/main/bootstrap.sh | bash
# atau:  git clone https://github.com/NetGeo-Network-Simmulation/netgeo.git && cd netgeo && ./install.sh   (Windows: .\install.ps1)
```

Installer membuat secret, membangun stack (PostgreSQL + FastAPI + React di belakang nginx), menunggu
`/api/health`, lalu mencetak URL (`http://localhost:8090`, dokumentasi API di `/docs`). Flag berguna: `--rebuild`,
`--down`, `--reset` (menghapus data), `./uninstall.sh [--purge]`.

**Headless (bentuk 4).** `python packaging/launcher.py --no-window` (atau `NETGEO_NO_WINDOW=1`) menjalankan backend
lokal dan membuka browser biasa.

**Engine remote dan peta offline.** Di `Settings -> Runtime` pilih lokasi engine; aplikasi native juga bisa langsung
memakai engine remote dengan `netgeo --engine-origin https://host:port`. Untuk basemap offline penuh jalankan
`./install.sh --offline-map=/path/ke/region.mbtiles` atau salin file ke `~/.config/netgeo/offline-map.mbtiles`.

Detail lebih lanjut: [NetGeo/11_INSTALLATION.md](NetGeo/11_INSTALLATION.md) (panduan instalasi langkah demi langkah) dan
[packaging/README.md](packaging/README.md) (isi tiap aset rilis, penyambungan peta offline).

<details>
<summary>Menjalankan backend / frontend langsung (pengembangan)</summary>

```bash
# Backend
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000   # http://localhost:8000/docs
pytest -q

# Frontend
cd frontend
npm install
npm run dev                                 # http://localhost:5180
```

</details>

---

## Kenapa engine ini layak dipercaya

Kebanyakan simulator hanya konsisten dengan dirinya sendiri. NetGeo juga menjalankan **tes oracle**: topologi
yang sama dijalankan sekali di engine Python deterministik dan sekali di container **FRR 10.7** nyata, lalu
hasilnya dibandingkan dengan aturan RFC, bukan format CLI atau waktu.

| Perbandingan | Aturan RFC | Hasil |
|---|---|---|
| Pemilihan DR/BDR OSPF (RFC 2328 s9.4/s7.3), non-preemptive | Siapa yang terpilih, dan router berprioritas lebih tinggi yang datang belakangan tidak menggeser incumbent | **Cocok** |
| BGP best-path - AS-path terpendek | Rute dengan AS-path lebih pendek menang | **Cocok** |
| BGP best-path - eBGP atas iBGP | Rute hasil eBGP dipilih atas iBGP bila semua hal lain sama | **Cocok** |

Nol ketidakcocokan pada kasus yang sudah dijalankan. Lihat [`backend/tests/ORACLE_HARNESS.md`](backend/tests/ORACLE_HARNESS.md)
untuk cara menyusun satu kasus. Tie-breaker local-pref, ORIGIN, dan MED juga punya kasus oracle (`test_oracle_bgp.py`). Workflow oracle berjalan sesuai permintaan dan mingguan, bukan check wajib.

---

## Batasan yang diketahui

Ditulis apa adanya, karena fitur yang diketahui belum ada lebih baik daripada klaim yang ternyata rusak:

- IS-IS hanya level-2 single-area. LDP "lite" (tanpa sesi LDP nyata); rute VPNv4 dan EVPN lewat jalur samping
  yang disederhanakan, bukan sesi MP-BGP penuh.
- Tanpa RSVP-TE dan tanpa EVPN Type-5 atau anycast gateway.
- QoS dan TCP adalah model perilaku; TCP bukan stack transport byte-akurat.
- Impor config hanya memahami config mirip IOS dan RouterOS, dan mengabaikan stanza yang tidak dikenal.
- Installer Windows x64 sudah dipasang dan dipakai di Windows 11 asli; build arm64 dan macOS belum dicoba di perangkat asli.
- Bentuk server bersama (5) belum punya isolasi multi-tenant.
- Bentuk 2 (Google Maps) belum ada, dan bentuk 1 butuh file MBTiles agar benar-benar offline.
- Emulasi butuh Podman rootless, jadi hanya Linux.

---

## Roadmap

Arah, bukan janji atau jadwal:

- **Engine:** cross-check oracle untuk tie-breaker BGP sisanya, sesi MP-BGP nyata untuk VPNv4/EVPN, IS-IS level 1.
- **Distribusi:** verifikasi ujung ke ujung build macOS dan Windows arm64, bundle basemap offline, bentuk Google Maps.
- **Pustaka perangkat:** naikkan kualitas bukti (grafik V / UNVERIFIED adalah papan skornya), lebih banyak cakupan 3D, vendor pack sebagai bundle `.ngpack`, penempatan site outdoor dan tower.
- **Emulasi:** lebih banyak NOS lewat bring-your-own-image, dan desktop administrator tersimulasi.
- **Produk:** lokalisasi UI dan portal pustaka device-pack yang bisa dijelajahi.

**Stack:** Python 3.12+, FastAPI, Pydantic, PostgreSQL, Pytest / React 18, TypeScript, Vite, Zustand, React Flow, MapLibre GL, three.js, Tailwind CSS /
Docker Compose di belakang nginx, PyInstaller + jendela native (Rust/WebView2 di Windows, Qt di Linux, WKWebView di macOS), Podman rootless.

---

## Kontribusi

Kontribusi disambut. Mulai dari [CONTRIBUTING.md](CONTRIBUTING.md) (setup lokal, perintah CI, alur branch/PR).

- Patuhi [Kode Etik](CODE_OF_CONDUCT.md).
- Sign-off tiap commit dengan [DCO](DCO): `git commit -s`.
- **Aturan allowlist repo:** repo publik ini hanya berisi aplikasi, panduan instalasi, dan dokumen legal/kolaborasi.
  `scripts/check_repo_allowlist.py` membaca [`scripts/repo_allowlist.txt`](scripts/repo_allowlist.txt) dan menggagalkan CI untuk
  selain itu (catatan riset, hasil QA, dokumen desain, data lokal, secret, logo vendor). Cek lokal dengan
  `python3 scripts/check_repo_allowlist.py`.
- Buat ulang grafik di atas dengan `python3 scripts/gen_readme_stats.py` setelah mengubah device pack atau tes.
- Bug dan ide: [Issues](https://github.com/NetGeo-Network-Simmulation/netgeo/issues).

## Keamanan

Laporkan kerentanan secara **privat** lewat GitHub private vulnerability reporting, lihat [SECURITY.md](SECURITY.md).

## Kebijakan penandatanganan kode

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org)
Apa yang ditandatangani, siapa yang menyetujui, dan bagaimana rilis dibangun: [Kebijakan penandatanganan kode](CODE_SIGNING_POLICY.md).

## Lisensi dan kepemilikan

- **Lisensi:** [Apache-2.0](LICENSE) - Hak cipta 2026 Muhammad Surya Ragasin dan kontributor NetGeo ([NOTICE](NOTICE)).
  Lisensi pihak ketiga: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) dan [SBOM](sbom/netgeo.cdx.json).
- **Pemilik dan pemegang hak cipta:** Muhammad Surya Ragasin ([@suryaex](https://github.com/suryaex)), berawal dari lingkungan Politeknik Negeri Sriwijaya (D4 Teknik Telekomunikasi).
- **Merek dagang:** semua nama produk dan perusahaan yang disebut adalah merek dagang pemiliknya masing-masing. Logo berada di luar
  pemberian lisensi Apache-2.0 dan dipangkas dari setiap model 3D dan bundle yang dipublikasikan. Rincian, image NOS, dan ketentuan tile peta: [LEGAL.md](LEGAL.md).
