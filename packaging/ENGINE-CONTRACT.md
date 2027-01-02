# Engine sidecar contract (v1.3 shell seam)

How a desktop shell (pywebview today, Tauri later) runs the NetGeo engine as a
child process. Code of record: `packaging/shell_contract.py` and
`_run_engine` / `_start_local_backend` in `packaging/launcher.py`.

## Start

    <python> launcher.py engine [--port N]      # frozen build: <netgeo-binary> engine [--port N]

- `engine` is a hidden mode (not in `--help`): uvicorn only, no window.
- Binds `127.0.0.1` only; there is no host option. `--port 0` (the default)
  picks a free loopback port; otherwise 1-65535. `NETGEO_ENGINE_PORT` is the
  env fallback; anything else exits non-zero with `invalid --port`.
- Runs in mode `headless`: the native-session secret is NOT enabled.
- Optional env: `NETGEO_STATE_STORE` / `XDG_CONFIG_HOME` (state, default
  `~/.config/netgeo/state.json`), `XDG_STATE_HOME` (logs), `NETGEO_ALLOWED_HOSTS`
  (the engine adds its own loopback Host values itself).

## Ready line

stdout carries exactly one line, once `/api/health` is reachable:

    NETGEO_ENGINE_READY port=<n>

All other output (including uvicorn) goes to stderr. The setup token and any
secret are never printed. If startup fails the process exits non-zero without
the line; a shell should time out and kill it.

## In WSL (Windows)

`engine --native --port N` is started by the Windows launcher inside WSL. The first stdin line is JSON: `setup` and
`native` (the two secrets), `env` (settings) and `paths` (settings whose value is a Windows path). The engine then runs in
mode `native-offline`, takes no lock on the state file (the launcher holds it) and prints the same ready line.

## Health

`GET http://127.0.0.1:<n>/api/health` -> 200, JSON
`{"status": "ok", "app": "NetGeo", "version": ...}` (`HEALTH_PATH`).

## Authenticated session for the window

Existing flow (used by the pywebview launcher in `native-offline` mode, which
runs the engine in-process):

1. Launcher generates a one-time setup token and a per-start native secret
   (`secrets.token_urlsafe`), kept in process memory only
   (`app.core.native_session.enable_native_session`).
2. Window loads `shell_contract.claim_url(...)` =
   `GET /api/auth/setup/claim?token=<setup>&native=<secret>&next=/?netgeoRuntime=<mode>&netgeoEngine=<origin>`.
   Server answers 303 to `next` and sets HttpOnly SameSite=Strict cookies
   scoped to `/api/auth`: the setup cookie (only while first-run setup is
   pending and the token is right) and the native cookie (only if the secret
   is right). A wrong value sets no cookie and gives no signal.
3. The SPA calls `POST /api/auth/native-session`. It exists only while the
   secret is enabled (404 otherwise), needs the native cookie, a loopback
   peer, a loopback Host, no proxy headers and no cross-origin `Origin`. It
   returns an admin JWT for `local-desktop`.

Open for a sidecar shell: `engine` mode is `headless`, so step 1 is skipped,
`native-session` answers 404, and the ready line does not carry the setup
token or secret. A sidecar window therefore has no password-less session yet;
it would show the normal login/first-run setup. Closing this needs a decision
on how the shell hands a secret to the engine without argv/env/stdout leaks
(for example a shell-generated secret on stdin or an inherited fd) plus
enabling `native-session` in `_run_engine`. Not implemented.

## Control file

Used by the in-process native window child to ask the parent launcher to
switch runtime profile. Not part of the sidecar seam; the engine ignores it.

- `switch.json` (`CONTROL_FILE_NAME`): one JSON object, written atomically.
  `{"mode": "native-offline", "engineOrigin": ""}` or
  `{"mode": "native-remote", "engineOrigin": "<http(s) origin>", "allowInsecureLan": true?}`.
  Validated by `validated_switch_command`; remote `http://` is refused unless
  loopback or the LAN opt-in is set.
- `ready` marker beside it: touched when the window has loaded.
- Persisted profile: `NETGEO_RUNTIME_CONFIG` or
  `$XDG_CONFIG_HOME/netgeo/runtime.json`.

## Shutdown

Send SIGTERM (or SIGINT), or close the engine's stdin (EOF). It stops uvicorn,
revokes its Host entries and exits 0 (20 s is a safe wait; then SIGKILL). A
shell should hold stdin open as a pipe so the engine dies with it. Windows:
no SIGTERM; use stdin EOF.

## Logs

`$XDG_STATE_HOME/netgeo/netgeo.log` (default `~/.local/state/netgeo/`;
Windows `%LOCALAPPDATA%\netgeo\`), rotating 1 MB x 3, plus
`netgeo-fault.log` for native crash stacks. stderr is mirrored into the log.
Best effort: a read-only home does not stop the engine.
