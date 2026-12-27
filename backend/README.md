# NetGeo — Backend

Backend NetGeo: **FastAPI (async) + engine simulasi discrete-event**.
Mengimplementasikan permukaan REST/WebSocket pada MASTER_SPEC §4 dan
men-*generate* config multi-vendor (ForgeOS: satu intent → banyak NOS, §5).

Paket vendor C9300-48P + NM-8X yang dapat dilepas dibangun dari entri katalog
`switches` dan GLB Blender NetGeo yang sudah ada:

```sh
python scripts/build_c9300_pack.py /tmp/cisco-c9300-48p-nm8x.ngpack
python scripts/build_c9300_pack.py --help
```

Unggah `.ngpack` melalui `POST /api/device-packs/install`, lalu aktifkan lewat
`POST /api/device-packs/cisco-c9300-48p-nm8x/enable`. Paket dimulai nonaktif;
`disable` dan `DELETE /api/device-packs/cisco-c9300-48p-nm8x` melepasnya.
Arsip hasil build bersifat generated dan tidak perlu di-commit. Entri asli
`switches` tetap tersedia selama tahap migrasi katalog.
Lisensi Apache-2.0 pada manifest hanya mencakup susunan data orisinal NetGeo
dan geometri GLB yang dibuat lewat Blender. Nama produk/merek Cisco dipakai
untuk identifikasi, sementara spesifikasi teknis adalah fakta yang dirujuk
dari dokumentasi resmi Cisco; NetGeo tidak mengklaim kepemilikan atau melisensikan
ulang nama maupun fakta tersebut. Tidak ada teks, logo, CAD, atau tekstur vendor
di dalam paket.

> Ada **dua jalur simulasi live** di belakang API ini — `/api/simulate`
> (flow engine sederhana, §4 di bawah) dan `/api/lab` (netstack
> packet-realistic dengan protokol penuh — OSPF/IS-IS/BGP/MPLS/VRRP/VXLAN,
> `/seek` time-travel, grading). §4 di bawah hanya mendokumentasikan jalur
> `/simulate`; untuk arsitektur lengkap kedua jalur (+ status jalur emulasi
> NOS yang belum berkabel), lihat
> [`../dev-docs/ARCHITECTURE.md`](../dev-docs/ARCHITECTURE.md) dan
> [`../dev-docs/ENGINE-GUIDE.md`](../dev-docs/ENGINE-GUIDE.md).

Selaras gaya proyek author (secureops/storagehub): app-factory FastAPI,
envelope respons `{success,data,message}` / `{success,error}`, settings via
`pydantic-settings`, hierarki `AppException`.

---

## 1. Arsitektur (diagram modul as-text)

```
                         HTTP / WebSocket (React frontend)
                                      │
┌─────────────────────────────────────────────────────────────────────┐
│  app/  (lapisan web — FastAPI, async)                                 │
│                                                                       │
│  main.py ── create_app() ── CORS ── error handlers ── routers         │
│     │                                                                 │
│     ├── api/                 (REST §4, mirror frontend client.ts)     │
│     │   ├── projects.py      GET/POST /projects, /{id}/topology       │
│     │   ├── nodes.py         POST/GET/PATCH/DELETE /nodes             │
│     │   ├── links.py         POST/PATCH/DELETE /links                 │
│     │   ├── scenarios.py     GET /scenarios?project_id                │
│     │   ├── simulate.py      POST /simulate (+ pause/resume/step/stop)│
│     │   ├── configs.py       POST /configs/generate, GET /configs     │
│     │   ├── ws.py            WS /ws/topology, /ws/console/{node_id}   │
│     │   └── deps.py          repo() + translate_not_found()           │
│     │                                                                 │
│     ├── services/            (logika domain)                          │
│     │   ├── sim.py           Topology → engine.NetworkModel → run     │
│     │   └── configgen.py     Node(+intent) → Jinja2 → config vendor   │
│     │                                                                 │
│     ├── store/               (persistensi — Dependency Inversion)     │
│     │   ├── memory.py        MemoryRepository  ← DEFAULT (dev/test)   │
│     │   └── postgres.py      PostgresRepository (sketsa, prod)        │
│     │                                                                 │
│     ├── models/schemas.py    Pydantic v2 = kontrak §4                 │
│     ├── core/                config, logging, errors                  │
│     ├── exceptions/          AppException + SimulationError           │
│     └── utils/               response envelope, ids (uuid4)           │
└───────────────────────────────────┬───────────────────────────────────┘
                                     │  (services memanggil engine — satu arah)
┌───────────────────────────────────▼───────────────────────────────────┐
│  engine/  (kernel simulasi — TANPA dependensi web/DB)                  │
│                                                                        │
│  simulation.py  Simulation ── Scheduler ── EventQueue (heap, deterministik) │
│  model.py       NetworkModel (networkx) ── NodeModel/LinkModel/InterfaceModel│
│  runtime.py     NodeRuntime (forwarding shortest-path, loss, MTU, TTL) │
│  packet.py      Packet                                                 │
│  netstack/            packet-realistic engine, live via app/services/  │
│                       netlab.py + /api/lab (dev-docs/ENGINE-GUIDE.md)  │
│  netstack/protocols/  OSPF/BGP/IS-IS/MPLS/VRRP/VXLAN proses per-Router │
│  emulation/     EmulationAdaptor (ABC) + NullEmulationAdaptor          │
│                 → target: containerlab/Docker untuk node mode="emul",  │
│                   TAPI belum ada pemanggil di luar engine/ hari ini    │
└────────────────────────────────────────────────────────────────────────┘
```

Prinsip kunci: **engine tidak meng-import app**. Aliran dependensi hanya satu
arah (`app/services → engine`), sehingga kernel bisa diuji & dipakai ulang tanpa
FastAPI/Postgres. Detail desain engine: [`engine/README.md`](engine/README.md).

---

## 2. Tech stack

- **Python 3.12** + **FastAPI** (async), **Pydantic v2**, **Uvicorn**
- **networkx** — representasi graph topologi di engine
- **Jinja2** (SandboxedEnvironment) — template config per-vendor (`config-gen/`)
- **PostgreSQL** (`asyncpg` + SQLAlchemy 2.0 async) — target produksi
- **Redis** — state realtime / pub-sub fan-out WS / job queue (roadmap)
- Test: **pytest** + **pytest-asyncio** + **httpx**

> Default store **in-memory** agar backend langsung *import-able & runnable*
> tanpa Postgres/Redis hidup (gaya smoke-test secureops/storagehub).

---

## 3. Menjalankan

```bash
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # opsional; default sudah jalan

# server dev
uvicorn app.main:app --reload --port 8000
#   Swagger : http://localhost:8000/docs
#   Health  : http://localhost:8000/api/health
```

### Smoke test (import OK)

```bash
python -c "from app.main import app; print('netgeo backend imports OK')"
```

### Test suite

```bash
pytest            # 20 test: engine determinisme, config-gen multi-vendor, API
```

---

## 4. Alur request → engine / config-gen

**Simulasi** (`POST /api/simulate`)

```
client → api/simulate.start_simulation
       → store.topology(project_id)                 # ambil Topology (§4)
       → services/sim.run_once(topo, seed, horizon)
            → build_model(topo)                      # Topology → NetworkModel
                                                     #   Mbps→bit/s, ms→s
            → Simulation(model, seed).inject(probe)  # paket uji antar host
            → sim.run()                              # drain EventQueue (DES)
       ← {state:"completed", result:{delivered,dropped,avg_latency_s,...}}
```
Determinisme: `EventQueue` mengurut `(time, type, seq)` dan semua keputusan
acak (loss) memakai `random.Random(seed)` — run dengan model+seed sama identik
(kontrak "verify in simulation before deploy", §5).

**Config-gen ForgeOS** (`POST /api/configs/generate`)

```
client → api/configs.generate_config
       → store.get_node(node_id)
       → services/configgen.build_artifact(node, vendor)
            → vendor_for(node, requested)            # default: node.nos
            → _context(node)                         # node + intent → konteks rata
            → Jinja2 SandboxedEnvironment.render()   # config-gen/templates/<vendor>.j2
       → store.add_config(artifact)                  # riwayat append-only
       → store.update_node(config_ref=artifact.id)
       ← ConfigArtifact{vendor, format, content, generated_at}
```
Satu `node.intent` (mis. BGP/OSPF/EVPN) bisa dirender ke `ios/junos/eos/routeros/
vyos/frr/forgeos` — itulah "satu intent → banyak config vendor".

---

## 5. Permukaan API (§4)

| Method | Path | Keterangan |
|---|---|---|
| GET/POST | `/api/projects` | daftar / buat project |
| GET | `/api/projects/{id}` | detail project |
| GET | `/api/projects/{id}/topology` | project + nodes + links |
| POST | `/api/nodes` | buat node (+ interfaces) |
| GET/PATCH/DELETE | `/api/nodes/{id}` | detail / ubah / hapus (cascade link) |
| POST | `/api/links` | buat link |
| PATCH/DELETE | `/api/links/{id}` | ubah / hapus |
| GET | `/api/scenarios?project_id=` | daftar scenario |
| POST | `/api/simulate` | jalankan run; `+ /{id}/pause\|resume\|step\|stop` |
| POST | `/api/configs/generate` | generate config (multi-vendor / ForgeOS) |
| GET | `/api/configs?node_id=` | riwayat artifact node |
| GET | `/api/lab/{project_id}/status` | status lab netstack (dibangun on-demand, packet-realistic) |
| POST | `/api/lab/{project_id}/ping`, `/traceroute`, `/cli` | diagnostik & CLI live di netstack |
| POST | `/api/lab/{project_id}/seek` | time-travel — rebuild + replay journal ke event tertentu |
| GET | `/api/projects/{id}/panel-state?nodes=a,b` | state panel depan (port/LED/layar), maks 500 id — lihat §5.1 |
| POST | `/api/projects/{id}/nodes/{nid}/panel-action` | tombol fisik `{"button":"power\|reset\|uid\|mode\|up\|down\|ok\|esc"}` — lihat §5.1 |
| POST | `/api/racks/{id}/breakers` | MCB -48 V on/off `{"circuit":"load:<node>:<psu>\|node:<dcdu>\|rack:<rack>:<A\|B>\|battery:<rectifier>\|spare:<unit>:<n>","on":false}`; beban tanpa suplai lain ikut padam (`Rack.unfed`) dan hidup lagi saat MCB dinyalakan |
| POST | `/api/racks/{id}/separate-power` | pindahkan rectifier dan baterai ke rak sendiri; DCDU tetap di rak beban |
| WS | `/ws/topology` | status node/link, telemetry realtime; `panel-sub` -> delta `panel` (§5.1) |
| WS | `/ws/console/{node_id}` | stream konsol node (`/lab`) |

`/api/lab/*` lengkap (rute sebenarnya) ada di `app/api/lab.py` — tabel ini
ringkasan, bukan spesifikasi penuh. Detail alur `/lab` ada di
`dev-docs/ENGINE-GUIDE.md`, bukan §4 di bawah (yang khusus `/simulate`).

### 5.1 Panel state (rak 3D)

`GET /api/projects/{id}/panel-state?nodes=<id,id,...>` (JWT, maks 500 id, lebih -> 422 `too_many_nodes`; id yang bukan node project dilewati):

```json
{ "t": 12.5, "nodes": { "<node_id>": {
    "power": "on|off|booting",
    "ports": { "<iface>": [link, act, speed_code, duplex] },
    "leds":  { "sys": "green|amber|off|blink", "psu1": "...", "fan": "...", "uid": "..." },
    "screen": null } } }
```
`"screen": {"lines": ["..."]}` bila perangkat punya layar. `t` = sim time lab (0.0 bila lab belum dibangun).

* `link` 0/1: 1 hanya bila port admin-enabled, kabel `up`, port lawan admin-enabled, dan kedua sasis `on`. `act` 0-3: bucket frame/s
  dari delta counter interface lab sejak sampel terakhir (>=250 ms, dibagi semua klien): 0 diam, 1 <10/s, 2 <100/s, 3 lebih; 0 bila lab belum ada.
  `speed_code`: 0 down, 1 10M, 2 100M, 3 1G, 4 10G, 5 25G, 6 40G, 7 >=100G; kecepatan = min(port, port lawan, `link.bandwidth`).
  `duplex`: 1 full (0 hanya bila `node.intent.duplex[iface]=="half"`).
* `power`: `off` bila `power_state=off` atau graf feed (PWR-2a) menyatakan node mati; `booting` selama `BOOT_S` (25 s, jam dinding) setelah reset/power-on.
* LED (netral vendor): `sys` off/blink(booting)/amber(PSU redundan kehilangan feed, UPS di baterai, kabel `errored`)/green; `psuN` green=terumpan,
  amber=terhubung tapi feed mati, off=tanpa feed (tanpa graf feed: semua green); `fan` green saat hidup; `uid` blink saat locator menyala.
* Layar (beberapa halaman, dibalik dengan `up`/`down`, `esc` ke halaman pertama, `ok` memilih beban typical/maksimum): UPS -> `[nama, LOAD %, RUNTIME min,
  INPUT MAINS|BATTERY|NONE, BATT %]` (tegangan input tidak dimodelkan; BATT turun linear sepanjang runtime saat di baterai), lalu beban, baterai, tentang. ATS, rectifier
  dan PDU berlayar: sumber, beban W dan A. Perangkat lain hanya bila pack mendeklarasikan `physical.screen`: port hidup, alamat, daya, tentang. Selain itu `null`.

WebSocket `/ws/topology?project=<id>&token=...`: klien kirim `{"type":"panel-sub","nodes":[...]}` (ganti langganan; maks 500). Server mengirim
`{"type":"panel","t":..,"d":{node_id:{"ports":{iface:[..]}}}}` hanya port yang berubah (frame pertama = baseline penuh), digabung maks 4 Hz per koneksi,
tanpa frame bila tak ada perubahan.

`POST .../panel-action` `{"button": ...}` -> `{"ok","button","applied","power_state","uid_led","booting_s"}`. Tombol tiap perangkat = `physical.buttons`
pack bila ada, kalau tidak `power`,`reset`,`uid`,`mode`; perangkat berlayar juga `up`,`down`,`ok`,`esc` (pasif/`class` tanpa layar -> tidak ada). Tombol tak dikenal/tak dimiliki -> 409 `unknown_button`; `reset` saat mati -> 409
`powered_off`. `power` memanggil `/nodes/{id}/power` (toggle) lalu boot; `reset` = boot (port down `BOOT_S`, event bus `node.panel` phase `booting` lalu `online`);
`uid` membalik `node.uid_led`; `mode` mengganti arti lampu port (`leds.mode`: `speed`, `duplex`, `dark`; tidak ada = link/aktivitas). Tiap aksi masuk log audit `netgeo.audit`.
Katalog pack di-cache 30 s (invalidasi saat pack di-enable/disable).

Sukses mengembalikan model §4 langsung; error memakai envelope
`{"success":false,"error":{"code","message"}}`.

---

## 6. Lapisan store & jalan ke produksi

API hanya bergantung pada *surface* `MemoryRepository` (Dependency Inversion),
jadi pindah ke Postgres **tidak mengubah satu pun handler API**:

- `store/memory.py` — default, async-lock, untuk dev & test.
- `store/postgres.py` — **sketsa** SQLAlchemy 2.0 async (asyncpg) yang
  meng-implementasi surface yang sama. DDL kanonik (index/constraint) dimiliki
  agent `db-devops-architect` di `infra/db/schema.sql`. Aktifkan dengan
  mengganti `app/store/get_repo()`.

---

## 7. Roadmap / item terbuka

- Template `config-gen/`: blok EVPN-VXLAN asli untuk NX-OS dan Junos belum ditulis
  (lihat [`config-gen/README.md`](../config-gen/README.md), bagian "Roadmap / item terbuka").
- Kontrak tipe frontend (`frontend/src/api/types.ts`, `client.ts`) harus tetap identik dengan
  `app/models/schemas.py`; ubah keduanya bersamaan.
- Adaptor emulasi konkret (mis. containerlab) bergantung pada runtime kontainer dan image NOS
  di lingkungan pengguna; default tetap `NullEmulationAdaptor`.
