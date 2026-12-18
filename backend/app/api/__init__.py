"""HTTP + WebSocket API. Endpoints mirror MASTER_SPEC §4 and the frontend
``src/api/client.ts`` exactly.

Auth strategy (RB-01):
  * The auth router (/api/auth/login, /api/auth/me) is included WITHOUT the
    auth dependency so that /login is publicly reachable.
  * Every other router is included with ``dependencies=[Depends(get_current_user)]``
    so authentication is enforced at the router level — individual handlers do
    not need to repeat the dependency.
  * Health/readiness endpoints defined in main.py stay public.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api import (
    admin,
    auth,
    auto_rack,
    configs,
    device_types,
    education,
    emulation_images,
    fiber,
    lab,
    links,
    maps,
    modules,
    nodes,
    panel,
    physical,
    power,
    projects,
    report,
    rf,
    scenarios,
    signal,
    simulate,
    system,
    twin,
    ui_prefs,
    update,
    vms,
    whatif,
    wireless,
)
from app.api.deps import get_current_user

# Centralised auth dependency list — applied to every protected router.
_require_auth = [Depends(get_current_user)]

api_router = APIRouter(prefix="/api")

# ---- Public ----------------------------------------------------------------
# Login is intentionally unauthenticated.  /me protects itself at handler level.
api_router.include_router(auth.router)

# ---- Protected (JWT required) ----------------------------------------------
api_router.include_router(projects.router, dependencies=_require_auth)
api_router.include_router(nodes.router, dependencies=_require_auth)
api_router.include_router(panel.router, dependencies=_require_auth)   # front-panel state + buttons (3D rack view)
api_router.include_router(modules.router, dependencies=_require_auth)   # slots / transceivers / rack power
api_router.include_router(auto_rack.router, dependencies=_require_auth)   # UX-BE auto-rack
api_router.include_router(links.router, dependencies=_require_auth)
api_router.include_router(physical.router, dependencies=_require_auth)
api_router.include_router(power.router, dependencies=_require_auth)   # PWR-2a feed graph
api_router.include_router(fiber.router, dependencies=_require_auth)
api_router.include_router(report.router, dependencies=_require_auth)
api_router.include_router(twin.router, dependencies=_require_auth)
api_router.include_router(scenarios.router, dependencies=_require_auth)
api_router.include_router(whatif.router, dependencies=_require_auth)
api_router.include_router(simulate.router, dependencies=_require_auth)
api_router.include_router(configs.router, dependencies=_require_auth)
api_router.include_router(system.router, dependencies=_require_auth)
api_router.include_router(ui_prefs.router, dependencies=_require_auth)   # RC3: UI prefs survive a new native origin
api_router.include_router(update.router, dependencies=_require_auth)   # RB-05
api_router.include_router(signal.router, dependencies=_require_auth)
api_router.include_router(device_types.router, dependencies=_require_auth)
api_router.include_router(wireless.router, dependencies=_require_auth)
api_router.include_router(rf.router, dependencies=_require_auth)   # NG-RF-01
api_router.include_router(lab.router, dependencies=_require_auth)
api_router.include_router(education.router, dependencies=_require_auth)   # NG-EDU-01/02
api_router.include_router(maps.router, dependencies=_require_auth)   # OFFLINE-MAP-1
api_router.include_router(admin.router, dependencies=_require_auth)   # N-7
api_router.include_router(emulation_images.router, dependencies=_require_auth)   # BYOI
api_router.include_router(vms.router, dependencies=_require_auth)                # VM nodes
