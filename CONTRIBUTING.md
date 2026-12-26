*Versi Inggris: [CONTRIBUTING.en.md](CONTRIBUTING.en.md)*

# Contributing to NetGeo

Terima kasih sudah mau berkontribusi. Dokumen ini memuat semua yang kamu butuhkan untuk mengirim PR pertama.

## Setup dev

Cara termudah memakai container, jadi Python, Node, dan pustakanya tidak menyentuh komputermu. Yang dibutuhkan hanya Podman atau Docker.

```bash
git clone https://github.com/NetGeo-Network-Simmulation/netgeo.git
cd netgeo
./netgeo.sh dev      # http://localhost:5180, berubah langsung saat kode disimpan
./netgeo.sh test     # tes backend dan cek tipe frontend; tambahkan nama berkas tes untuk sebagian saja
./netgeo.sh shell    # terminal berisi semua alat pengembangan
```

### Tanpa container

Butuh Python 3.12+ dan Node 22.23.4+.

```bash
git clone https://github.com/NetGeo-Network-Simmulation/netgeo.git
cd netgeo

# Backend — venv dibuat manual (installer Docker tidak membuatnya)
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd ..

# Frontend
cd frontend && npm ci && cd ..
```

Untuk menjalankan stack lengkap (Postgres, Redis, nginx) pakai Docker: `make install`, lalu `make up`. Itu tidak diperlukan untuk menjalankan tes.

## Verifikasi sebelum PR

```bash
# Backend — tidak butuh database
cd backend && .venv/bin/python -m pytest -q -W ignore::DeprecationWarning
.venv/bin/ruff check .

# Frontend
cd frontend && npm run typecheck && npm run build
```

`ruff` ada di `backend/requirements.txt` (bagian dev/test), jadi `pip install -r requirements.txt` di atas sudah mencakupnya.

CI di GitHub Actions menjalankan pengecekan yang sama di tiap PR — gagal CI, PR-nya tidak di-merge.

### Tes jalur emulasi NOS (marker `podman`)

Tes yang menyentuh `PodmanAdaptor` (`tests/test_podman_adaptor.py` dst.) ditandai `@pytest.mark.podman` dan otomatis **di-skip** kalau socket rootless Podman tidak aktif — mesin tanpa Podman tetap hijau. Untuk benar-benar menjalankannya (dibutuhkan kalau kerja di `emul/`):

```bash
systemctl --user enable --now podman.socket   # sekali saja, per user, tanpa sudo
cd backend && .venv/bin/python -m pytest -m podman tests/test_podman_adaptor.py -q
```

## Branch & PR

- Tiap kontributor kerja di **branch sendiri** (bukan langsung ke `main`). Pola nama: `<area>/<slug>`, awalan `area` sesuai `CODEOWNERS`: `proto/` (protokol di `netstack/protocols/`), `rf/` (RF/wireless), `emul/` (jalur emulasi NOS), `ui/` (frontend), `docs/`, `fix/` (bugfix lintas-area). Contoh: `proto/isis-lsp-refresh`, `ui/rack-panel-resize`.
- **Satu PR = satu slice.** Jangan gabung beberapa perubahan tak berkaitan dalam satu PR — memudahkan review dan revert.
- Push branch → buka PR ke `main`. PR **wajib** lewat review Surya (satu-satunya maintainer).
- **Squash merge** — selalu, bukan rekomendasi; histori branch pribadi dihapus otomatis setelah merge.
- **Branch `main` dilindungi**: tidak bisa push langsung, tidak bisa force-push.

## Aturan commit

- Pesan: `<scope>: <imperative>` — scope ringkas (engine, frontend, rf, tests, docs, ci), kalimat dalam Bahasa Indonesia atau Inggris, tanpa titik akhir.
- Author: identitas kontributor masing-masing (nama + email yang sama dengan akun GitHub-nya). **Jangan pakai author orang lain.**
- **Sign-off DCO** di setiap commit (`git commit -s`, lihat bagian DCO di bawah).
- **Tanpa jejak AI**: tidak ada trailer `Co-Authored-By:` untuk asisten AI, tidak ada baris "Generated with …". Commit harus tampil sebagai karya kontributor manusianya.
- Bump versi kalau slice menyentuh app (bukan hanya docs/CI): edit `backend/app/core/config.py` + `frontend/package.json`, naik `v1.<minor>.<NNN>` (NNN jalan terus, jangan reset). Tag `v1.<minor>.<NNN>` di commit bump.

## Developer Certificate of Origin (DCO)

Teks lengkap ada di berkas [`DCO`](DCO). Sign-off `-s` wajib di setiap commit. Perilaku di komunitas diatur [Code of Conduct](CODE_OF_CONDUCT.md).

NetGeo berlisensi Apache-2.0. Untuk menjaga opsi lisensi ke depan tetap
bersih, tiap commit harus ditandatangani (`Signed-off-by:`) sebagai
pernyataan bahwa kamu berhak mengirim kontribusi itu:

```bash
git commit -s -m "scope: pesan commit"
```

`-s` menambahkan baris `Signed-off-by: Nama Kamu <email@kamu>` di akhir
pesan commit — pakai nama + email yang sama dengan commit author (lihat
"Aturan commit" di atas). Lupa `-s`? Tambahkan belakangan dengan
`git commit --amend -s` (sebelum push) tanpa mengubah isi commit.

Dengan menandatangani, kamu menyatakan (teks DCO 1.1 resmi, developercertificate.org):

```
Developer Certificate of Origin
Version 1.1

Copyright (C) 2004, 2006 The Linux Foundation and its contributors.

Everyone is permitted to copy and distribute verbatim copies of this
license document, but changing it is not allowed.

Developer's Certificate of Origin 1.1

By making a contribution to this project, I certify that:

(a) The contribution was created in whole or in part by me and I
    have the right to submit it under the open source license
    indicated in the file; or

(b) The contribution is based upon previous work that, to the best
    of my knowledge, is covered under an appropriate open source
    license and I have the right under that license to submit that
    work with modifications, whether created in whole or in part
    by me, under the same open source license (unless I am
    permitted to submit under a different license), as indicated
    in the file; or

(c) The contribution was provided directly to me by some other
    person who certified (a), (b) or (c) and I have not modified
    it.

(d) I understand and agree that this project and the contribution
    are public and that a record of the contribution (including all
    personal information I submit with it, including my sign-off) is
    maintained indefinitely and may be redistributed consistent with
    this project or the open source license(s) involved.
```

Workflow `.github/workflows/dco.yml` memeriksa setiap commit non-merge di PR:
kalau ada yang tidak punya baris `Signed-off-by:`, check `dco` gagal dan PR
tidak bisa di-merge. Memperbaikinya tanpa mengubah isi commit:

```bash
git rebase --signoff origin/main     # tambah sign-off ke semua commit di branch
git push --force-with-lease          # hanya ke branch pribadimu, bukan main
```

Check ini baru aktif setelah workflow-nya ada di repo (setelah push); sampai
itu, sign-off tetap wajib sebagai aturan.

## Yang tidak boleh di-commit

- `docs/` (folder lokal-only, di `.gitignore`): berisi catatan internal, screenshot, hostname/IP, kredensial. `dev-docs/` (di root, di luar `docs/`) adalah folder terpisah yang justru **wajib** ter-track — dokumentasi kontributor publik.
- File apa pun berisi password, token, PAT, IP host internal.
- Hasil tes lokal (`__pycache__/`, `node_modules/`, `.pytest_cache/` sudah masuk `.gitignore`).

## Allowlist repo publik

Repo publik hanya berisi **aplikasi** (source, skrip build/packaging, aset runtime, tes, CI), **panduan instalasi**, dan **dokumen legal/kolaborasi**. Riset, laporan/render QA, dokumen desain, rencana/briefing internal, catatan agent, scratch, tekstur logo vendor, GLB asli berlogo (`frontend/public/3d-local/`), data/state lokal, rahasia, dan hasil build **tidak boleh** masuk.
Sumber tunggal aturannya: [`scripts/repo_allowlist.txt`](scripts/repo_allowlist.txt) (dicerminkan di `.gitignore`). `python3 scripts/check_repo_allowlist.py` (juga dijalankan CI dan `backend/tests/test_repo_allowlist.py`) gagal bila ada file ter-track di luar daftar, cocok pola deny, atau `.gitignore` menyimpang.
`.gitignore` tidak menghentikan `git add -f`; guard itulah yang menjaganya. Butuh path baru? Ubah `repo_allowlist.txt` dan `.gitignore` dalam PR yang sama, dan jelaskan alasannya.

## Dokumentasi arsitektur

Sebelum menyentuh kode, baca [`dev-docs/`](dev-docs/): `ARCHITECTURE.md`
(orientasi, tiga jalur eksekusi engine), `ENGINE-GUIDE.md` (model objek
netstack + kontrak determinisme), `ADDING-A-PROTOCOL.md` (resep tambah
protokol), `TESTING.md` (struktur test + aturan timer), `FRONTEND-GUIDE.md`
(struktur `frontend/src/`). Dokumen di bawah ini melengkapi, bukan
menduplikasi — bagian "Kode ada di mana" dan peringatan choke-point tetap
di sini.

## Kode ada di mana

- `backend/engine/netstack/` — engine protokol (device, frames, routing, `protocols/*.py`). Simulasi paket sesungguhnya.
- `backend/app/` — API FastAPI + service layer di atas engine.
- `frontend/src/` — UI React.

Dua file adalah **choke-point yang disengaja**, bukan area kerja bebas: `backend/app/services/netlab.py` (satu-satunya jembatan `app/` ↔ `engine/netstack/` — protokol baru wajib didaftarkan di sini) dan `frontend/src/api/client.ts` (satu-satunya API client — endpoint baru wajib nambah baris di sini). Keduanya selalu butuh review pemilik area (lihat `.github/CODEOWNERS`), jangan kaget kalau PR yang menyentuhnya diminta perubahan.

## Scope slice

Prinsipnya minimal dan lean: satu slice = satu tujuan. Utamakan stdlib sebelum menambah dependency — kalau beberapa baris sudah cukup, jangan tarik library baru. Kalau satu PR menyentuh lebih dari 3 area engine yang tak berkaitan, pecah jadi beberapa PR kecil.

Menambah atau menaikkan dependency (`backend/requirements*.txt`, `packaging/requirements.txt`, `frontend/package.json`)? Jalankan `python scripts/gen_third_party.py` dan commit `THIRD_PARTY_NOTICES.md`, `sbom/netgeo.cdx.json`, `scripts/third_party_python.json`. Dependency yang ikut terdistribusi dan berlisensi GPL/AGPL/LGPL atau tak dikenal ditolak lint lisensi kecuali ada alasan tercatat di `scripts/license_allowlist.json` — diputuskan maintainer, bukan di PR. Lisensi dan kebijakan konten pihak ketiga: [LEGAL.md](LEGAL.md).

## Tanya / diskusi

Buka issue dengan template (`bug` atau `feature`) — Surya review. Kerentanan keamanan **jangan** lewat issue publik: ikuti [SECURITY.md](SECURITY.md).

---

## Vault memory (opsional — untuk kontributor tetap)

NetGeo punya **vault memory**: repo privat terpisah berisi catatan arah proyek, antrean kerja, dan pelajaran teknis lintas-sesi. **Kamu tidak butuh akses vault untuk berkontribusi** — semua yang wajib ada di `README.md`, dokumen ini, dan kode itu sendiri.

Vault berguna kalau kamu jadi kontributor tetap dan ingin tahu *kenapa* sesuatu diputuskan begitu. Aksesnya diberikan per-orang oleh Surya; minta lewat issue atau kontak langsung.

Kalau sudah punya akses:

- **Baca dulu**: `MEMORY.md` (indeks) → `netgeo-dev-workflow.md` → `netgeo-next-plan.md` (antrean kerja terkini).
- **Aturan tulis**: `.claude/vault-rules.md` — sebagian catatan hanya boleh diubah Surya.
- **Sinkron**: vault adalah repo git; `git pull` sebelum membaca, `git push` setelah menulis.
