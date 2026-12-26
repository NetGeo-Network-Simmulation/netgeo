#!/usr/bin/env bash
# NetGeo in a sandbox: one script for the desktop, a server, and development (Linux, WSL, macOS).
#
# Usage: ./netgeo.sh <command>
#   app       run NetGeo on this computer and open it (http://localhost:8090)
#   server    run it for the whole network, and start it again after a reboot
#   dev       run the source of this checkout with live reload (http://localhost:5180)
#   test      run the backend tests and the frontend type check of this checkout
#   shell     open a shell with every development tool
#   status    show what is running
#   stop      stop it; projects are kept
#   remove    delete the containers, images and shortcut; add --data to delete the projects as well
# Options: --yes  install Podman without asking when no container engine is found
# Environment: HTTP_PORT (default 8090), DEV_PORT (5180), API_PORT (8000), NETGEO_ENGINE (podman or docker)
#
# Python, Node and every library live in the container. On the computer itself this script only adds the container engine
# (when there is none), one menu shortcut, and images and volumes whose names start with "netgeo-sandbox". For "server" with
# Podman it also turns on Podman's own service that starts containers again after a reboot (your user only).
set -euo pipefail
cd "$(dirname "$0")"

NAME=netgeo-sandbox
PORT="${HTTP_PORT:-8090}"; WEB="${DEV_PORT:-5180}"; API="${API_PORT:-8000}"
SHORTCUT="${XDG_DATA_HOME:-$HOME/.local/share}/applications/netgeo-sandbox.desktop"
CMD="${1:-help}"; [ $# -gt 0 ] && shift
YES=0; DATA=0; REST=()
for a in "$@"; do case "$a" in --yes) YES=1 ;; --data) DATA=1 ;; *) REST+=("$a") ;; esac; done

say() { printf '\033[0;34m▸\033[0m %s\n' "$*"; }
ok()  { printf '\033[0;32m✓\033[0m %s\n' "$*"; }
die() { printf '\033[0;31m✗\033[0m %s\n' "$*" >&2; exit 1; }
root() { if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo "$@"; fi; }

find_engine() {
  ENGINE="${NETGEO_ENGINE:-}"
  if [ -z "$ENGINE" ]; then
    for e in podman docker; do
      if command -v "$e" >/dev/null 2>&1 && "$e" info >/dev/null 2>&1; then ENGINE=$e; return; fi
    done
  fi
}

need_engine() {
  find_engine
  [ -n "$ENGINE" ] && return
  local install
  if   command -v apt-get >/dev/null; then install="apt-get install -y podman"
  elif command -v dnf     >/dev/null; then install="dnf install -y podman"
  elif command -v pacman  >/dev/null; then install="pacman -S --noconfirm podman"
  elif command -v zypper  >/dev/null; then install="zypper install -y podman"
  else die "No container engine found. Install Podman or Docker, then run this again."; fi
  if [ "$YES" = 0 ]; then
    [ -t 0 ] || die "No container engine found. Run: sudo $install   (or add --yes)"
    read -r -p "NetGeo needs Podman, a container engine that runs without root. Install it now with 'sudo $install'? [y/N] " answer
    case "$answer" in y|Y|yes) ;; *) die "Nothing was installed." ;; esac
  fi
  if [ "${install%% *}" = apt-get ]; then root apt-get update -qq; fi
  # shellcheck disable=SC2086
  root $install
  find_engine
  [ -n "$ENGINE" ] || die "Podman is installed but does not answer. See: podman info"
}

build() { # target
  say "Building the $1 image (the first time takes a few minutes)"
  local ignore=()
  [ "$ENGINE" = podman ] && ignore=(--ignorefile infra/docker/sandbox.Dockerfile.dockerignore)
  local log; log="$(mktemp)"
  DOCKER_BUILDKIT=1 $ENGINE build ${ignore[@]+"${ignore[@]}"} -f infra/docker/sandbox.Dockerfile --target "$1" -t "$NAME-$1" . >"$log" 2>&1 \
    || { tail -40 "$log" >&2; die "The image could not be built. Full log: $log"; }
  rm -f "$log"
}

run_app() { # address, restart policy
  need_engine
  build app
  $ENGINE rm -f "$NAME" >/dev/null 2>&1 || true
  # no privileges, a read-only system, and only its own volume to write to
  $ENGINE run -d --name "$NAME" --restart "$2" -p "$1:$PORT:8090" -v "$NAME-data:/data" \
    --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges --pids-limit 512 --memory 3g "$NAME-app" >/dev/null
  for _ in $(seq 1 60); do curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1 && break; sleep 1; done
  curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1 || { $ENGINE logs --tail 30 "$NAME" >&2; die "NetGeo did not start."; }
  URL="http://localhost:$PORT"
  if [[ "$(curl -fsS "http://127.0.0.1:$PORT/api/auth/setup")" == *'"setup_required":true'* ]]; then
    URL="$URL$($ENGINE logs "$NAME" 2>&1 | sed -n 's/^NETGEO_SETUP //p' | tail -1)"
    ok "NetGeo is running. Create the administrator account here (this link works once):"
  else
    ok "NetGeo is running:"
  fi
  echo "    $URL"
}

shortcut() {
  [ "$(uname)" = Linux ] || return 0
  mkdir -p "$(dirname "$SHORTCUT")"
  cat > "$SHORTCUT" <<EOF
[Desktop Entry]
Type=Application
Name=NetGeo (sandbox)
Comment=Network lab running in a container
Exec=sh -c "$ENGINE start $NAME && sleep 3 && xdg-open http://localhost:$PORT"
Icon=$PWD/packaging/icons/netgeo-256.png
Categories=Education;Network;
EOF
}

dev_run() { # extra run flags..., then the command after --
  local flags=() user=()
  while [ "$1" != "--" ]; do flags+=("$1"); shift; done; shift
  # rootless Podman: root in the container is you, so new files are yours. Docker: be that user explicitly.
  [ "$ENGINE" = docker ] && user=(--user "$(id -u):$(id -g)")
  mkdir -p frontend/node_modules  # the mount point of the packages volume: Docker would make it as root
  flags+=(-i); if [ -t 0 ]; then flags+=(-t); fi
  $ENGINE run --rm --init ${user[@]+"${user[@]}"} --security-opt label=disable --security-opt no-new-privileges \
    -v "$PWD:/src" -v "$NAME-node:/src/frontend/node_modules" -v "$NAME-dev-data:/data" ${flags[@]+"${flags[@]}"} "$NAME-dev" "$@"
}
NODE_DEPS='cd /src/frontend && { cmp -s package-lock.json node_modules/.netgeo-lock || { echo "Installing the interface packages" && npm ci --no-audit --no-fund --loglevel=error && cp package-lock.json node_modules/.netgeo-lock; }; }'

case "$CMD" in
  app)
    run_app 127.0.0.1 no
    shortcut
    if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v xdg-open >/dev/null; then xdg-open "$URL" >/dev/null 2>&1 || true; fi
    [ "$(uname)" = Darwin ] && open "$URL" || true ;;
  server)
    run_app 0.0.0.0 always
    if [ "$ENGINE" = podman ] && [ "$(id -u)" -ne 0 ] && command -v systemctl >/dev/null; then
      systemctl --user enable podman-restart.service >/dev/null 2>&1 || true
      echo "    To start it before anyone logs in: sudo loginctl enable-linger $(id -un)"
    fi
    IP="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')"
    echo "    From other computers: http://${IP:-<address of this computer>}:$PORT (open TCP $PORT in the firewall if it is closed)" ;;
  dev)
    need_engine; build dev
    say "Interface: http://localhost:$WEB   API: http://localhost:$API/docs   (Ctrl+C stops both)"
    dev_run --name "$NAME-dev" -p "127.0.0.1:$WEB:5180" -p "127.0.0.1:$API:8000" -- bash -c "$NODE_DEPS
      cd /src/backend && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 --ws websockets & cd /src/frontend && exec npm run dev -- --host 0.0.0.0" ;;
  test)
    need_engine; build dev
    dev_run -- bash -c "cd /src/backend && ruff check --no-cache . && python -m pytest -q -p no:cacheprovider ${REST[*]:-} && $NODE_DEPS && npx tsc --noEmit -p ." ;;
  shell)
    need_engine; build dev
    dev_run -- bash ;;
  status)
    need_engine; $ENGINE ps -a --filter "name=$NAME" ;;
  stop)
    need_engine; $ENGINE stop "$NAME" "$NAME-dev" 2>/dev/null || true; ok "Stopped. Projects are kept." ;;
  remove)
    need_engine
    $ENGINE rm -f "$NAME" "$NAME-dev" >/dev/null 2>&1 || true
    $ENGINE rmi -f "$NAME-app" "$NAME-dev" >/dev/null 2>&1 || true
    $ENGINE volume rm "$NAME-node" "$NAME-dev-data" >/dev/null 2>&1 || true
    rm -f "$SHORTCUT"
    if [ "$DATA" = 1 ]; then $ENGINE volume rm "$NAME-data" >/dev/null 2>&1 || true; ok "Removed, projects included."
    else ok "Removed. Projects are kept in the volume $NAME-data; './netgeo.sh remove --data' deletes them."; fi ;;
  help|-h|--help) sed -n '4,21p' "$0" | sed 's/^# \{0,1\}//' ;;
  *) die "Unknown command: $CMD. See: ./netgeo.sh help" ;;
esac
