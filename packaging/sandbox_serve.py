"""The container's process: the engine and the built interface on one port, for ./netgeo.sh app|server.

The container has its own loopback, so it listens on every address inside; ./netgeo.sh decides which address of the computer reaches it."""
import os
import secrets

import launcher

os.environ.setdefault("NETGEO_SETUP_TOKEN", secrets.token_urlsafe(24))
uvicorn, app = launcher._bundled_backend()
launcher._mount_frontend(app)
print(f"NETGEO_SETUP /api/auth/setup/claim?token={os.environ['NETGEO_SETUP_TOKEN']}", flush=True)  # read by netgeo.sh on the first run
uvicorn.run(app, host="0.0.0.0", port=8090, ws="websockets", proxy_headers=False, log_level="warning")
