# netgeo-wire

Uplink NAT rootless untuk node `cloud`, Linux saja: socket datagram (Relay) <-> `passt`.

## Build dan tes (dari Windows, jalankan hasilnya di Linux/WSL)

```powershell
rustup target add x86_64-unknown-linux-musl
$env:CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER = "rust-lld"
cargo test --no-run --target x86_64-unknown-linux-musl   # lalu jalankan biner tes di WSL
cargo build --release --target x86_64-unknown-linux-musl
```

## Sudah dibuktikan (probe Python, bukan kode ini; Fedora 44 WSL, passt 20261002)

- Framing `u32 BE + frame`; DHCP untuk MAC lab dibalas. Tanpa default route di host, `-a/-n/-g` wajib.
- TCP dari lab ke internet (1.1.1.1:53) tersambung dengan `--no-map-gw`.
- Default passt membuka loopback host lewat alamat gateway; `--no-map-gw` menutupnya.
- `--no-map-gw` TIDAK menutup alamat host sendiri, karena itu `netgeo-wire` memfilter tujuan non-publik dan semua
  alamat IPv4 milik host (`getifaddrs`, dibaca ulang tiap 2 detik). Dari 10.0.2.0/24 hanya gateway .2 dan DNS .3.

## Hasil biner asli (Rust 1.100.1, Fedora 44 WSL, VM palsu lewat socket datagram)

5 tes unit lulus (18 Des, termasuk filter alamat host). ARP dan DHCP dibalas (DNS 10.0.2.3), TCP ke 1.1.1.1:53 tersambung, DNS example.com dijawab,
akses ke host (lewat gateway maupun alamatnya) tidak dijawab, passt tidak tertinggal setelah proses dihentikan.

## Integrasi engine

Kabel dari VM ke node `cloud` dengan `intent.uplink.mode == "nat"` menyalakan uplink
(`engine/emulation/cloud_nat.py`, `VmLab._sync`). Biner dicari di `$NETGEO_WIRE` lalu `PATH`; `passt` harus ada.
Satu kabel per node cloud. Proses berhenti saat kabel/VM hilang atau NetGeo mati (stdin tertutup).

## Pemaketan

`packaging/netgeo.spec` memasukkan biner musl ke bundel Linux bila sudah di-build (CI `desktop.yml` dan
`build-in-container.sh` mem-build-nya); `cloud_nat.wire_program()` mencarinya di `$NETGEO_WIRE`, lalu di bundel,
lalu `PATH`. Paket .deb/.rpm merekomendasikan `passt`.

## Belum ada

- Container <-> cloud dan mode bridge.
- Pilihan "Host adapter" di UI diabaikan: passt memakai default route host.
- Lebih dari satu perangkat per uplink (perlu switch di depannya).
- Belum diuji dengan QEMU asli dan belum diukur throughput-nya.
