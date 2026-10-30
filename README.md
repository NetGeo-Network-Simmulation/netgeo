*Bahasa: Indonesia | [English](README.en.md)*

<div align="center">

# NetGeo

**Rancang, simulasikan, dan rencanakan jaringan besar dalam satu workspace self-hosted.**

Simulasi level paket, emulasi NOS nyata, perencanaan rak/fisik/3D, dan GIS, berdampingan.

[![CI](https://github.com/NetGeo-Network-Simmulation/netgeo/actions/workflows/backend.yml/badge.svg)](https://github.com/NetGeo-Network-Simmulation/netgeo/actions)
[![Release](https://img.shields.io/github/v/release/NetGeo-Network-Simmulation/netgeo?include_prereleases)](https://github.com/NetGeo-Network-Simmulation/netgeo/releases)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)
![Python](https://img.shields.io/badge/python-3.12+-blue)
![React](https://img.shields.io/badge/react-18-61dafb)

</div>

<!-- TODO(screenshot): gambar hero, mis. .github/assets/hero.png - kanvas topologi + peta + rak 3D dalam satu tampilan.
     Jangan merujuk ke docs/ (lokal-only). Tambahkan file-nya, lalu ganti komentar ini dengan tag <img>. -->

---

## Apa ini, dalam 30 detik

NetGeo untuk **insinyur jaringan yang merancang jaringan wireless, backbone, dan datacenter berskala besar**
dan ingin memeriksa desainnya sebelum menyentuh perangkat. Kamu menggambar topologi (atau mengimpor config
perangkat asli), lalu mengerjakannya dari empat sisi dalam satu aplikasi:

1. **Simulasi** - netstack deterministik level paket (VLAN, STP, OSPF, IS-IS, BGP, MPLS, VXLAN/EVPN, NAT, ACL,
   QoS...) sekelas Packet Tracer, lengkap dengan capture paket dan konsol per perangkat. Tanya "apakah A bisa
   menjangkau B?" dan dapat keputusan routing-nya sebagai bukti.
2. **Emulasi** - jalankan software routing nyata (FRR, BIRD, Open vSwitch, plus VyOS dan Nokia SR Linux dari
   image yang kamu bangun atau sediakan) di container Podman rootless, lalu bandingkan dengan simulator.
3. **Rencana jaringan fisik** - rak, daya, anggaran fiber, dan model 3D perangkat dari pustaka data perangkat vendor.
4. **Rencana di peta** - site, link RF dan coverage, profil elevasi, basemap offline (GIS).

NetGeo juga men-generate config multi-vendor dari satu intent, mengimpor config ke "digital twin", dan punya
fitur lab/penilaian untuk pengajaran. Kanal rilis: **beta** (lihat tabel status jujur di bawah).

<!-- TODO(screenshot): .github/assets/topology.png (kanvas + konsol), .github/assets/rack-3d.png (elevasi rak),
     .github/assets/map-rf.png (peta dengan link RF). -->
*Screenshot sedang disiapkan.*

---

## Tentang / Kepemilikan

- **Apa ini:** laboratorium sumber terbuka untuk simulasi jaringan, emulasi NOS nyata, dan digital twin
  fisik/rak, untuk belajar dan rekayasa jaringan. Dimulai di lingkungan Politeknik Negeri Sriwijaya.
- **Pemilik proyek dan pemegang hak cipta:** Muhammad Surya Ragasin ([@suryaex](https://github.com/suryaex)).
- **Lisensi:** [Apache-2.0](LICENSE).
- **Merek dagang:** nama dan logo vendor adalah milik pemiliknya masing-masing. Logo tidak termasuk lisensi
  Apache-2.0 dan dipangkas dari semua model 3D dan bundel yang dipublikasikan ([LEGAL.md](LEGAL.md)).
- **Berkontribusi:** [CONTRIBUTING.md](CONTRIBUTING.md), [Code of Conduct](CODE_OF_CONDUCT.md), dan
  sign-off [DCO](DCO) pada setiap commit.

---

## Status fitur

"Stable" berarti terimplementasi untuk cakupan yang didokumentasikan, diuji di CI, dan dipakai rutin. "Beta"
berarti jalan tetapi punya celah yang tercatat di kolom catatan, atau belum divalidasi di luar tes dan oracle
yang disebut. "Planned" berarti belum ada. Produk secara keseluruhan ada di kanal **beta**.

| Area | Status | Catatan |
|---|---|---|
| Netstack L2/L3: MAC learning, VLAN 802.1Q, STP/RSTP, LACP, routing statis, NAT44, ACL, DHCP, DNS, dual-stack IPv4/IPv6 | Stable | Engine deterministik, Python murni |
| OSPF (multi-area, DR/BDR) | Stable | Pemilihan DR/BDR cocok dengan FRR 10.7 di tes oracle |
| BGP (FSM, best-path, route reflector, community) | Beta | Oracle mencakup AS-path terpendek dan eBGP atas iBGP; local-pref/ORIGIN/MED bisa diatur tetapi belum dicek-silang dengan FRR |
| IS-IS, MPLS (LDP-lite, L3VPN dasar), Segment Routing di atas OSPF, VXLAN/EVPN, VRRP | Beta | IS-IS hanya L2 single-area; LDP, VPNv4, dan EVPN lewat jalur samping yang disederhanakan, bukan sesi penuh; tanpa RSVP-TE dan EVPN Type-5 |
| QoS (antrean DSCP, policing, shaping), state machine TCP, NAT64, NPTv6, DNS64 | Beta | Model perilaku, bukan transport stack akurat sampai byte |
| Capture paket (ekspor pcapng), konsol per perangkat (gaya IOS-XE, EOS, Junos, RouterOS, VRP, SR OS) | Beta | Dialek konsol hanya mendekati CLI aslinya |
| Emulasi NOS nyata (FRR, BIRD, Open vSwitch, VyOS, SR Linux lewat BYOI) | Beta | Linux dengan Podman rootless; image tidak dibundel (lihat [LEGAL.md](LEGAL.md)) |
| Generasi config (13 template NOS target) | Beta | Divalidasi offline terhadap Batfish dan model YANG Nokia lewat workflow CI khusus yang masih dibuktikan |
| Impor config ke digital twin + reachability | Beta | Dialek IOS-like dan RouterOS, parse parsial secara desain |
| Perencanaan RF: path loss (FSPL, Okumura-Hata, COST-231, ITU-R P.1546 lite), PtP/PtMP, raster coverage, rain fade, elevasi/LOS | Beta | Alat bantu perencanaan, bukan pengganti tool RF berlisensi |
| Anggaran fiber, plant fisik, rak, daya | Beta | |
| Pustaka perangkat dan model 3D | Beta | 159 catatan perangkat dari 102 vendor (lihat [network/devices/bundles/INVENTORY.md](network/devices/bundles/INVENTORY.md)); mutu bukti berbeda per catatan, dan belum semuanya punya model 3D |
| Fitur lab dan penilaian, laporan | Beta | |
| Peta GIS, MBTiles offline | Beta | Tile online secara default; offline butuh file MBTiles yang kamu sediakan |
| Aplikasi desktop native (AppImage, .deb, .rpm) | Beta | Terverifikasi di Linux |
| Installer Windows native | Beta | Sudah dibangun dan diperiksa, belum diverifikasi end-to-end di Windows asli |
| Native + Google Maps | Planned | Integrasinya belum ada |
| Isolasi multi-tenant di bentuk server bersama | Planned | Satu instance, satu set data |
| Lokalisasi UI, portal pustaka device pack | Planned | |

Hal yang tidak dimodelkan engine ada di [Batasan yang diketahui](#batasan-yang-diketahui).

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
 simulator paket              container NOS yang diatur      template Jinja2:
 deterministik (Python murni) Podman (FRR, BIRD...)          satu intent -> banyak config NOS

 network/devices   device pack (JSON + model GLB dari Blender), bundel .ngpack yang bisa dilepas
```

Engine `/simulate` level-alir yang lebih lama masih ada selama UI-nya dipensiunkan. Dokumentasi
pengembang ada di [dev-docs/](dev-docs/).

---

## Cara pasang

NetGeo dirilis dalam lima bentuk. Baca dulu tabelnya
sebelum milih. Ukuran filenya memang besar, dan itu disengaja — window native-nya asli, jadi ikut
membawa runtime Qt sendiri. Itu bukan bug yang perlu "dioptimasi".

| # | Bentuk | Frontend | Backend | Peta | Status |
|---|---|---|---|---|---|
| 1 | Native, sepenuhnya offline | window native | lokal | tile open-source | **siap bila MBTiles lokal dipasang** — engine + socket lokal; tanpa file peta, hanya basemap yang fallback online |
| 2 | Native + Google Maps | window native | lokal | Google Maps API | **belum dibangun** — integrasinya belum ada |
| 3 | Native + backend remote | window native | server sendiri | online | **siap** — pilih server di `Settings → Runtime`; REST dan WebSocket berpindah bersama |
| 4 | Headless | browser | lokal | online atau lokal | **sudah jalan** — `--no-window` (lihat di bawah) |
| 5 | Online penuh | browser | server sendiri | online | **sudah jalan** — ini instalasi Docker di bawah |

### Unduh rilis (jalur tercepat)

Ambil aset dari tag terbaru di [Releases](https://github.com/NetGeo-Network-Simmulation/netgeo/releases/tag/v1.2.125.2):

| Aset | Platform | Apa isinya |
|---|---|---|
| `NetGeo-x86_64.AppImage` | Linux | Window Qt native, tanpa langkah instalasi — `chmod +x`, jalankan |
| `netgeo_1.2.125.2_amd64.deb` | Debian/Ubuntu | `apt` yang pasang dependensi Qt |
| `netgeo-1.2.125.2-1.x86_64.rpm` | Fedora/RHEL | `dnf` yang pasang dependensi Qt |
| `netgeo-1.2.125.2-setup.exe` | Windows | Installer window native — tetap perlu QA di Windows asli |
| `netgeo-linux-x86_64.tar.gz` | Linux | Bundle onedir, extract lalu jalankan `netgeo` |

Ketiganya (AppImage, exe, tarball) sama-sama lewat jalur window native (bentuk #1/#2/#3 di atas,
minus bagian yang belum dibangun). Jadi hari ini perilakunya persis bentuk #4: backend lokal, peta
online. Isi tiap aset dan cara buildnya ada di `packaging/README.md`.

Punya Fedora, RHEL, Debian, atau Ubuntu? Pakai `.deb`/`.rpm`, bukan AppImage. Paket ini
mendaftarkan dependensinya, jadi `apt`/`dnf` yang pasang runtime Qt/QtWebEngine buat kamu —
bukan kamu yang bawa semuanya sendiri seperti AppImage.

```
sudo apt install ./netgeo_1.2.125.2_amd64.deb    # Debian, Ubuntu
sudo dnf install ./netgeo-1.2.125.2-1.x86_64.rpm # Fedora, RHEL
```

Copot lewat `apt remove netgeo` / `dnf remove netgeo` kapan saja — keduanya cuma menghapus file
yang mereka pasang sendiri di `/opt` dan `/usr`, tidak pernah menyentuh `~/.config/netgeo/`, jadi
peta offline kamu aman.

### Instalasi Docker / server (bentuk #5 — online penuh)

Ini yang kamu perlukan untuk instance bersama yang diakses lewat browser.

**Prasyarat:** Git, Docker + Docker Compose, port **8090** yang bebas (override dengan
`HTTP_PORT`). Di Linux installer otomatis memasang Docker (Fedora, Ubuntu, Debian, RHEL, Arch); di
Windows/macOS pasang Docker Desktop dulu.

```bash
curl -fsSL https://raw.githubusercontent.com/NetGeo-Network-Simmulation/netgeo/main/bootstrap.sh | bash
```

atau manual:

```bash
git clone https://github.com/NetGeo-Network-Simmulation/netgeo.git
cd netgeo
./install.sh          # Linux / macOS
.\install.ps1         # Windows PowerShell
```

Installer membuat secret, build stack-nya (PostgreSQL + FastAPI + React di belakang nginx),
menunggu `/api/health`, lalu mencetak:

```
On this machine  ->  http://localhost:8090
On the network   ->  http://<LAN-IP>:8090
API docs         ->  http://<LAN-IP>:8090/docs
```

| Perintah | Efek |
|---|---|
| `./install.sh --rebuild` | Rebuild paksa, tanpa cache |
| `./install.sh --down` | Hentikan stack |
| `./install.sh --reset` | Hentikan dan hapus semua data |
| `HTTP_PORT=9000 ./install.sh` | Pakai port lain |
| `./uninstall.sh` | Uninstall, data + config sistem tetap ada |
| `./uninstall.sh --purge` | Bersih total — volume data, image lokal, update-watcher, aturan firewall, `/var/lib/netgeo` |

> Sudah terlanjur hapus folder repo-nya? `--purge` tetap bisa menemukan jejak Docker NetGeo lewat
> nama:
> ```bash
> curl -fsSL https://raw.githubusercontent.com/NetGeo-Network-Simmulation/netgeo/main/uninstall.sh | sudo bash -s -- --purge --yes
> ```

<details>
<summary>Jalankan backend / frontend langsung (development)</summary>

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

### Mode headless (bentuk #4)

Backend jalan lokal, UI kebuka di browser biasa, bukan window native — pilihan jujur kalau kamu
tidak mau dependensi desktop, atau lagi di mesin tanpa display sama sekali:

```bash
python packaging/launcher.py --no-window
NETGEO_NO_WINDOW=1 python packaging/launcher.py   # same thing, for systemd units
```

### Runtime native: socket lokal atau remote

Di **Settings → Runtime**, profil #1 memakai REST dan WebSocket same-origin pada port acak
launcher native. Profil #4 juga memakai same-origin secara default, atau dapat memakai engine
loopback terpisah seperti `http://127.0.0.1:8000` (hanya localhost/127.0.0.1/[::1]). Profil #3
dan #5 menerima origin server dengan port opsional, misalnya `https://netgeo.example.com:8443`.
Host dan port ditampilkan di Settings; `/api` dan WebSocket memakai endpoint yang sama. Endpoint
yang dikonfigurasi diperiksa kesehatannya sebelum disimpan dan klien dimuat ulang.
Server remote harus menjalankan NetGeo versi ini atau lebih baru agar CORS loopback native diterima.
Profil #2 tetap dinonaktifkan sampai integrasi Google Maps dan pengelolaan API key tersedia; profil
#4 tetap harus dimulai lewat `--no-window`. Untuk memulai native langsung dengan engine remote tanpa
menjalankan backend bundled, gunakan `netgeo --engine-origin https://host:port` atau
`NETGEO_ENGINE_ORIGIN=https://host:port netgeo`. Launcher memverifikasi `/api/health`, menyajikan
frontend lokal saja, lalu memasangkan REST dan WebSocket ke origin remote yang sama. Headless-local
dapat mengunci endpoint dengan `--engine-host` dan `--engine-port` (atau env sepadan). Pergantian
dari Settings pada window native menyiapkan runtime baru sampai siap, menyimpan profil, lalu
mematikan runtime lama secara graceful; kegagalan mempertahankan runtime yang sedang aktif.

### Region peta offline

Backend bisa menyajikan tile basemap dari file `.mbtiles` lokal, jadi tidak perlu ambil dari
internet (`GET /api/maps/tiles/{z}/{x}/{y}`). Frontend otomatis pakai file itu kalau ada, dan balik
ke tile online begitu filenya tidak ada. Tidak ada region siap-pakai yang kami hosting — kamu yang
bawa filenya sendiri, atau kasih URL untuk mengambilnya:

```bash
./install.sh --offline-map=/path/to/region.mbtiles
./install.sh --offline-map-url=https://example.org/region.mbtiles
./install.sh --no-offline-map          # skip, no prompt
```

Installer Windows menanyakan hal yang sama di halaman wizard. Untuk menambah atau menghapus peta
belakangan, cukup taruh atau hapus filenya — tidak perlu jalankan installer lagi:

```bash
mkdir -p ~/.config/netgeo
cp my-region.mbtiles ~/.config/netgeo/offline-map.mbtiles   # install
rm ~/.config/netgeo/offline-map.mbtiles                      # remove, back to online tiles
```

Detail lengkap (lokasi file, aturan fallback, cara wizard Windows-nya dirakit) ada di
[`packaging/README.md`](packaging/README.md).

---

## Kenapa engine ini layak dipercaya

Kebanyakan simulator cuma konsisten dengan dirinya sendiri. NetGeo juga menjalankan **oracle test**:
topologi yang sama dijalankan sekali di engine Python deterministik dan sekali di container **FRR 10.7**
asli, lalu hasilnya dibandingkan dengan ketentuan RFC, bukan format CLI atau timing.

| Perbandingan | Ketentuan RFC | Hasil |
|---|---|---|
| Pemilihan DR/BDR OSPF (RFC 2328 §9.4/§7.3), non-preemptive | Siapa yang terpilih, dan router berprioritas lebih tinggi yang datang belakangan tidak menggantikan yang sudah menjabat | **Cocok** |
| BGP best-path - AS-path terpendek | Rute dengan AS-path lebih pendek menang | **Cocok** |
| BGP best-path - eBGP over iBGP | Rute hasil eBGP diutamakan atas iBGP kalau yang lain sama | **Cocok** |

Nol mismatch dari semua kasus yang sudah dijalankan. Lihat
[`backend/tests/ORACLE_HARNESS.md`](backend/tests/ORACLE_HARNESS.md) untuk cara sebuah kasus dibangun.
Tie-break yang tersisa (local-pref, ORIGIN, MED) bisa diatur sejak v1.2.123, tetapi kasus oracle-nya
belum ditulis. Workflow oracle jalan sesuai permintaan dan mingguan, dan bukan required check.

Start di bawah 3 detik, idle di bawah 300 MB RAM.

---

## Batasan yang diketahui

Ditulis terus terang, karena fitur yang belum ada tapi kamu tahu lebih baik daripada fitur yang diklaim
ada tapi rusak di tanganmu:

- IS-IS hanya level-2 single-area (tanpa L1, tanpa resync CSNP/PSNP). LDP versi "lite" (tanpa sesi LDP
  sungguhan); rute VPNv4 dan EVPN lewat jalur samping yang disederhanakan, bukan sesi MP-BGP penuh.
- Tidak ada RSVP-TE, serta tidak ada EVPN Type-5 atau anycast gateway.
- QoS dan TCP adalah model perilaku; TCP bukan transport stack akurat sampai byte.
- BGP local-pref/ORIGIN/MED belum dicek-silang dengan FRR; default tetap local-pref 100, origin IGP, MED 0.
- Impor config hanya memahami config IOS-like dan RouterOS, dan mengabaikan stanza yang tidak dikenal.
- Installer Windows sudah dibangun dan diperiksa, tetapi belum pernah dijalankan end-to-end di Windows asli.
- Bentuk server bersama (#5) tidak punya isolasi multi-tenant.
- Bentuk #2 (Google Maps) belum ada, dan bentuk #1 butuh file MBTiles yang kamu pasang agar benar-benar offline.
- Emulasi butuh Podman rootless, jadi hanya Linux.

---

## Roadmap

Arah, bukan janji atau jadwal:

- **Engine:** cek-silang oracle untuk tie-break BGP yang tersisa, sesi MP-BGP sungguhan untuk VPNv4/EVPN, IS-IS
  level 1, lebih banyak protokol yang dicek terhadap container NOS nyata.
- **Distribusi:** verifikasi end-to-end build native Windows (lalu macOS), bundel basemap offline yang tidak
  butuh jaringan, dan bentuk Google Maps.
- **Pustaka perangkat:** naikkan mutu bukti 159 catatan perangkat, tambah vendor pack sebagai bundel `.ngpack`
  yang bisa dilepas, dan tambah penempatan site dan tower outdoor.
- **Emulasi:** lebih banyak NOS vendor lewat bring-your-own-image, dan desktop administrator yang disimulasikan.
- **Produk:** lokalisasi UI dan pustaka device pack yang bisa dijelajahi.

---

## Teknologi yang dipakai

**Backend:** Python 3.12+, FastAPI (async), Pydantic, PostgreSQL, Pytest. **Frontend:** React 18 + TypeScript,
Vite, Zustand, React Flow, MapLibre GL, three.js, Tailwind CSS. **Infra:** Docker Compose di belakang nginx;
packaging native lewat PyInstaller + Qt (pywebview); Podman rootless untuk emulasi NOS.

---

## Kontribusi, keamanan, lisensi

- **Kontribusi:** mulai dari [CONTRIBUTING.md](CONTRIBUTING.md) (setup lokal, perintah CI, alur branch/PR).
  Commit perlu sign-off [DCO](DCO) (`git commit -s`); ikuti [Code of Conduct](CODE_OF_CONDUCT.md). Dokumen pengembang: [dev-docs/](dev-docs/).
  Bug dan ide: [Issues](https://github.com/NetGeo-Network-Simmulation/netgeo/issues).
- **Keamanan:** laporkan kerentanan secara privat, lihat [SECURITY.md](SECURITY.md).
- **Lisensi:** [Apache-2.0](LICENSE) - Copyright 2026 Muhammad Surya Ragasin dan kontributor NetGeo
  ([NOTICE](NOTICE)). Lisensi pihak ketiga: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) dan
  [SBOM](sbom/netgeo.cdx.json).
- **Merek dagang, logo, image NOS, tile peta:** [LEGAL.md](LEGAL.md) (dalam bahasa Inggris). Nama vendor adalah
  merek dagang pemiliknya; tidak ada image NOS proprietary yang dibundel; syarat tile peta menjadi tanggung
  jawab operator.

Dibuat oleh Muhammad Surya Ragasin (Politeknik Negeri Sriwijaya, D4 Teknik Telekomunikasi).
