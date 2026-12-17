# NetGeo headless server (#15)

The same packaged app, with no window, run as a service. It serves the engine and the web UI on
`127.0.0.1:8765` only. People reach it through a TLS reverse proxy, from a browser or from the
desktop app (`netgeo --engine-origin https://netgeo.example.com`).

## Linux (systemd)

The `.deb`/`.rpm` ship `/usr/lib/systemd/system/netgeo.service`, disabled.

```sh
sudo systemctl edit netgeo        # set NETGEO_ALLOWED_HOSTS=netgeo.example.com (see below)
sudo systemctl enable --now netgeo
journalctl -u netgeo | grep 'first-run setup link'
```

- **Data** lives in `/var/lib/netgeo`: the project store, the JWT key and the logs.
- **The service user** is a systemd `DynamicUser`. That user can run the simulator but not live
  NOS emulation, because rootless podman needs a real user with subuids. For emulation, override
  it with:
  ```ini
  [Service]
  DynamicUser=no
  User=netgeo
  ```
  Create that `netgeo` user with an entry in `/etc/subuid`.

## Windows (WinSW)

1. Download [WinSW](https://github.com/winsw/winsw/releases) `WinSW-x64.exe` (MIT licence).
2. Copy it into the NetGeo install folder, next to `netgeo.exe`, as `netgeo-service.exe`.
3. Copy `netgeo-service.xml` into the same folder.
4. From an elevated prompt in that folder, run:

```bat
netgeo-service.exe install
netgeo-service.exe start
```

Data and logs go to `%ProgramData%\NetGeo`. The first-run setup link is in
`%ProgramData%\NetGeo\logs\netgeo-service.out.log`.

## First run

The log prints a link of the form `http://127.0.0.1:8765/setup/claim?...`. It holds a one-time
token that creates the admin account. Open it from the server itself, or over an SSH tunnel:

```sh
ssh -L 8765:127.0.0.1:8765 server
```

Then open the link on your own machine. The token changes on every start, and the link stops
working once an admin exists.

## Reverse proxy

The engine answers only `Host` values listed in `NETGEO_ALLOWED_HOSTS`, plus loopback. WebSocket
`Origin` headers are checked the same way. So list the public name there, and let the proxy pass
`Host` through unchanged.

Caddy (TLS is automatic):

```
netgeo.example.com {
    reverse_proxy 127.0.0.1:8765
}
```

nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:8765;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;     # topology/console WebSockets
    proxy_set_header Connection "upgrade";
    proxy_read_timeout 1h;
}
```

`NETGEO_TRUSTED_PROXIES=127.0.0.1,::1` is already set in both service files. With it, rate limits
and audit logs see the real client from `X-Forwarded-For` rather than the proxy.

The local-desktop session is never offered here: no window means no native session.
