## Ringkasan / Summary

<!-- 1-3 kalimat: apa yang diubah dan kenapa. / 1-3 sentences: what changed and why. -->

## Tipe perubahan / Change type

<!-- Centang satu. / Tick one. -->

- [ ] Bug fix
- [ ] Fitur baru / New feature
- [ ] Refactor / cleanup (tanpa perubahan perilaku / no behaviour change)
- [ ] Docs / CI / tooling

## Terkait / Related

- Issue: #

## Yang diuji / Testing done

<!-- Centang yang dijalankan lokal. CI menjalankan semuanya. / Tick what you ran locally; CI runs all of it. -->

- [ ] `cd backend && .venv/bin/python -m pytest -q`
- [ ] `cd frontend && npm run typecheck && npm run build`
- [ ] Tes manual / Manual check

## Checklist

- [ ] Semua commit punya `Signed-off-by:` (`git commit -s`) - lihat / see [CONTRIBUTING.md](https://github.com/NetGeo-Network-Simmulation/netgeo/blob/main/CONTRIBUTING.md#developer-certificate-of-origin-dco)
- [ ] Author = identitas kontributor sendiri, bukan orang lain / Author is my own identity
- [ ] Tanpa `Co-Authored-By:` AI / `Generated with ...` / No AI co-author trailers
- [ ] Tidak ada `docs/` (folder lokal-only) / No `docs/` content (local-only folder)
- [ ] Tidak ada password, token, PAT, atau IP internal di diff / No secrets, tokens or internal hosts in the diff
- [ ] Dependency baru? Sudah jalankan / New dependency? Ran `python scripts/gen_third_party.py`
- [ ] Versi di-bump kalau menyentuh app / Version bumped if the app changed (`backend/app/core/config.py` + `frontend/package.json`)
