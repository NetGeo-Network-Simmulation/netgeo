*English version: [CODE_SIGNING_POLICY.en.md](CODE_SIGNING_POLICY.en.md)*

# Kebijakan penandatanganan kode NetGeo

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org)

Halaman ini menjelaskan apa yang ditandatangani NetGeo, siapa yang berhak menyetujui tanda
tangan, bagaimana rilis dibangun, dan data apa yang dikirim program lewat jaringan. Halaman ini
ditautkan dari halaman utama proyek (README) dan dari setiap halaman rilis.

## 1. Cakupan

| Artefak | Ditandatangani dengan | Cara verifikasi |
|---|---|---|
| Installer Windows `netgeo_<versi>_windows_<arch>.exe` | Authenticode, sertifikat diterbitkan SignPath Foundation, layanan penandatanganan SignPath.io | Properti berkas > Digital Signatures, atau `Get-AuthenticodeSignature` |
| Tag rilis Git `v*` | Kunci rilis OpenPGP (ed25519) milik maintainer | `git verify-tag <tag>` dengan kunci publik di `packaging/keys/netgeo-release.asc` |
| Artefak Linux (AppImage, `.deb`, `.rpm`, tarball) dan hash installer Windows | `SHA256SUMS` pada rilis, plus tanda tangan terpisah `SHA256SUMS.asc` (kunci OpenPGP yang sama) | `gpg --verify SHA256SUMS.asc SHA256SUMS && sha256sum -c SHA256SUMS` |

Hanya biner yang dibangun dari repositori ini oleh workflow CI publik
([`.github/workflows/desktop.yml`](.github/workflows/desktop.yml)) yang diajukan untuk
ditandatangani. Tidak ada yang ditandatangani dari mesin developer. Sidik jari kunci rilis ada
di [`packaging/keys/netgeo-release.fpr`](packaging/keys/netgeo-release.fpr) (setelah kunci dipublikasikan).

NetGeo berlisensi [Apache License 2.0](LICENSE). Perangkat lunak sumber terbuka tanpa lisensi
ganda komersial dan tanpa komponen proprietari (lihat [LEGAL.md](LEGAL.md) dan
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).

## 2. Peran tim

| Peran | Orang | Tanggung jawab |
|---|---|---|
| Author | Muhammad Surya Ragasin ([@suryaex](https://github.com/suryaex)) | Menulis dan meng-commit kode yang dibangun |
| Reviewer | Muhammad Surya Ragasin ([@suryaex](https://github.com/suryaex)) | Meninjau perubahan sebelum masuk `main` |
| Approver | Muhammad Surya Ragasin ([@suryaex](https://github.com/suryaex)) | Menyetujui tiap permintaan tanda tangan di SignPath dan membuat tag rilis bertanda tangan |

Saat ini proyek punya satu maintainer yang memegang ketiga peran. Bila maintainer lain
bergabung, namanya ditambahkan di sini dan peran dipisah sejauh memungkinkan. Asisten
pengkodean AI yang dipakai saat pengembangan adalah alat yang dioperasikan maintainer; mereka
bukan anggota tim, tidak punya akses SignPath atau kunci tanda tangan, dan tidak dapat
menyetujui rilis.

Syarat untuk setiap pemegang peran:

- Autentikasi multi-faktor (MFA) wajib di akun SignPath dan di akun GitHub pemilik repositori.
- Kunci rilis OpenPGP dilindungi passphrase yang hanya diketahui maintainer; kunci rahasia
  tidak pernah berada di CI.

## 3. Proses rilis dan persetujuan

1. Maintainer menyiapkan rilis di `main` dan membuat **tag beranotasi bertanda tangan**
   (`scripts/release/sign-release.sh tag vX.Y.Z`), lalu mem-push-nya.
2. Push tag menjalankan workflow CI publik. Workflow membangun frontend dan bundel desktop dari
   sumber pada tag, membangun installer Windows, dan mengunggahnya sebagai artefak CI tanpa tanda tangan.
3. Workflow mengajukan artefak itu ke SignPath. Kebijakan penandatanganan rilis di SignPath
   mewajibkan **persetujuan manual**; Approver memeriksa bahwa permintaan berasal dari
   repositori, tag, dan eksekusi workflow yang diharapkan, lalu menyetujuinya.
4. SignPath mengembalikan installer bertanda tangan. CI memverifikasi tanda tangan Authenticode
   dan membatalkan rilis bila tidak valid. Bila penandatanganan dikonfigurasi, installer tanpa
   tanda tangan tidak pernah dipublikasikan.
5. CI membuat rilis GitHub berisi semua artefak dan `SHA256SUMS`.
6. Maintainer menandatangani `SHA256SUMS` (`scripts/release/sign-release.sh sums vX.Y.Z`) dan
   melampirkan `SHA256SUMS.asc`.

Installer memuat nama produk "NetGeo" dan versi produk rilis pada metadata berkasnya. Versi
berasal dari satu sumber (`APP_VERSION` di `backend/app/core/config.py`).

## 4. Kebijakan privasi

NetGeo adalah aplikasi self-hosted. Tidak ada akun pada kami, tidak ada telemetri, analitik,
atau pelaporan crash. Proyek NetGeo tidak mengoperasikan server yang menerima data dari program.
Program tidak mengirim apa pun ke sistem jaringan lain kecuali Anda memintanya: tidak ada
permintaan keluar saat aplikasi dibuka atau berjalan di latar belakang pada pengaturan awal.
Program menghubungi layanan pihak ketiga berikut, dan hanya ini (diverifikasi di kode sumber:
kebijakan keamanan konten di `backend/app/main.py`, `frontend/src/config/`,
`frontend/src/services/`, `backend/app/services/`):

| Kapan | Tujuan | Yang dikirim |
|---|---|---|
| Anda membuka tampilan peta dan memilih lapisan tile | `server.arcgisonline.com` (Esri World Imagery dan World Hillshade), `*.tile.openstreetmap.org`, `*.tile.opentopomap.org` | Koordinat tile dan alamat IP Anda; header browser/webview |
| Anda mencari tempat | `nominatim.openstreetmap.org` | Teks pencarian dan alamat IP Anda |
| Anda mengimpor fitur peta suatu area | `overpass-api.de` | Kotak batas area dan alamat IP Anda |
| Profil elevasi/line-of-sight diminta | `api.open-elevation.com` | Koordinat yang ditanyakan dan alamat IP Anda |
| Cek pembaruan: Anda menekan "Check now" (tombol Updates di menu bar), atau Anda mengaktifkan pengecekan otomatis, saat NetGeo menanyakannya sekali setelah pertama dibuka atau di Settings > General (nonaktif secara default; env `NETGEO_AUTO_UPDATE_CHECK` untuk server/headless), maka saat aplikasi dibuka lalu tiap 24 jam | `api.github.com` (rilis/tag repositori NetGeo) | Permintaan (alamat IP server Anda, user agent `netgeo-updater`); tanpa data pemakaian |
| Anda menekan "Update": updater host | `github.com` (git fetch repositori) dan `api.github.com` | Permintaan protokol git dari host Anda |
| Anda membuka panel uplink node cloud | `1.1.1.1` port 53 (uji koneksi TCP dari backend) | Hanya pembukaan koneksi TCP; tanpa data |
| Anda menjalankan lab dengan image router sumber terbuka yang belum ada di mesin | `quay.io` (image FRR, digest dipatok) lewat Podman lokal Anda | Pull registry kontainer standar |
| Installer Windows, hanya bila Anda memilih "unduh dari URL yang saya tentukan" untuk peta offline | URL yang **Anda** ketik | Permintaan unduh biasa ke URL itu |

Kebijakan keamanan konten juga mengizinkan `*.basemaps.cartocdn.com`, tetapi saat ini tidak ada
kode yang memintanya. Peta offline (`.mbtiles`, berkas lokal) membuat tampilan peta berjalan
tanpa permintaan terkait peta. Data proyek, topologi, dan pengaturan tetap di mesin/server Anda;
aplikasi tidak mengunggahnya ke mana pun. Layanan pihak ketiga punya kebijakan privasi dan
ketentuan pakai sendiri (lihat [LEGAL.md](LEGAL.md) bagian 5).

## 5. Uninstall

- **Windows:** Settings > Apps > Installed apps > NetGeo > Uninstall, atau Start Menu > NetGeo >
  "Uninstall NetGeo". Installer bersifat per-pengguna (tanpa hak administrator).
- **Linux:** `packaging/linux/uninstall.sh` untuk instalasi tarball; AppImage: hapus berkasnya;
  `.deb`: `sudo apt remove netgeo`; `.rpm`: `sudo dnf remove netgeo`. Instalasi server: `./uninstall.sh`.

## 6. Melaporkan masalah

Masalah keamanan pada proses penandatanganan: lihat [SECURITY.md](SECURITY.md). Selain itu,
buka issue di repositori.

---

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org)
