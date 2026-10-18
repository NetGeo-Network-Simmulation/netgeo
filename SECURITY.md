*Versi Inggris: [SECURITY.en.md](SECURITY.en.md)*

# Security Policy

## Versi yang didukung

Hanya `main` (rilis terbaru) yang didukung. Tidak ada backport ke tag lama —
proyek ini punya satu maintainer, jadi jalur tercepat untuk perbaikan adalah
update ke commit/tag terbaru.

## Melaporkan kerentanan

**Jangan buka issue publik untuk kerentanan keamanan nyata** — itu memberi
tahu penyerang sebelum ada perbaikan.

Utama: GitHub [private vulnerability reporting](https://github.com/NetGeo-Network-Simmulation/netgeo/security/advisories/new)
(tab **Security** di repo → **Report a vulnerability**).

Alternatif, kalau tidak bisa memakai GitHub: kirim email ke
**`<SECURITY-CONTACT: maintainer wajib mengisi sebelum dipublikasikan>`**.
Email terenkripsi: **`<PGP-KEY-ATAU-"tidak tersedia": maintainer wajib mengisi>`**.

Sertakan:

- versi yang terdampak dan bentuk pasangnya (native, headless, Docker);
- langkah reproduksi atau proof of concept, dan dampak yang kamu perkirakan;
- apakah sudah publik, dan apakah kamu ingin dicantumkan sebagai pelapor.

## Dalam cakupan

API backend dan autentikasi, kanal WebSocket dan konsol, runtime lab
simulasi/emulasi (penanganan container dan Podman, BYOI), updater di dalam
aplikasi serta installer/packaging, import arsip proyek dan device pack
(path traversal, parsing tidak aman), dan penanganan secret.

## Di luar cakupan

- Kerentanan di dependensi pihak ketiga tanpa dampak khusus ke NetGeo (laporkan
  ke upstream; beri tahu kami kalau versi yang dipin perlu dinaikkan).
- Kelemahan yang hanya muncul di deployment yang salah konfigurasi (secret
  bawaan tidak diganti, instance terbuka ke internet tanpa reverse proxy
  atau TLS).
- Pengujian terhadap instance yang bukan milikmu, social engineering, serangan
  fisik, dan denial of service lewat volume semata.

## Ekspektasi respons

Ini proyek maintainer-tunggal (bukan tim korporat), jadi tidak ada SLA
formal. Target, bukan janji: acknowledgment dalam sekitar satu minggu; jadwal
perbaikan atau mitigasi setelah masalah terkonfirmasi, tergantung tingkat
keparahan dan waktu luang; disclosure terkoordinasi, secara default setelah
perbaikan dirilis atau 90 hari setelah laporan, mana yang lebih dulu. Kalau
tidak ada respons dalam 2 minggu, boleh follow-up lewat issue biasa tanpa
detail sensitif ("saya lapor advisory tanggal X, belum ada respons").
