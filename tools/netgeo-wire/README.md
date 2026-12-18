# netgeo-wire (DRAFT)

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
- `--no-map-gw` TIDAK menutup alamat host sendiri, karena itu `netgeo-wire` memfilter tujuan non-publik.

## Hasil biner asli (Rust 1.100.1, Fedora 44 WSL, VM palsu lewat socket datagram)

4 tes unit lulus. ARP dan DHCP dibalas (DNS 10.0.2.3), TCP ke 1.1.1.1:53 tersambung, DNS example.com dijawab,
akses ke host (lewat gateway maupun alamatnya) tidak dijawab, passt tidak tertinggal setelah proses dihentikan.

## Integrasi engine

Kabel dari VM ke node `cloud` dengan `intent.uplink.mode == "nat"` menyalakan uplink
(`engine/emulation/cloud_nat.py`, `VmLab._sync`). Biner dicari di `$NETGEO_WIRE` lalu `PATH`; `passt` harus ada.
Satu kabel per node cloud. Proses berhenti saat kabel/VM hilang atau NetGeo mati (stdin tertutup).

## Belum ada

- Container <-> cloud, mode bridge, dan pemaketan biner ke installer (sekarang dipasang manual).
- Pilihan "Host adapter" di UI diabaikan: passt memakai default route host.
- Lebih dari satu perangkat per uplink (perlu switch di depannya).
- Alamat publik milik host sendiri belum difilter. Belum diuji dengan QEMU asli dan belum diukur throughput-nya.
