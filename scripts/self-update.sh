#!/usr/bin/env bash
#
# NetGeo self-update — the single, auditable script the in-app updater runs.
#
# It pulls the latest released tag (or the configured branch) and reinstalls the
# stack by re-running the canonical installer, so the rebuild always matches how
# the operator deployed (dev gateway vs --prod). The backend never executes
# anything else: POST /api/update/apply only triggers *this* file.
#
#   scripts/self-update.sh --check     # print current vs latest, exit
#   scripts/self-update.sh --apply     # pull + reinstall + restart (default)
#   scripts/self-update.sh --watch     # poll for the trigger file, then --apply
#
# Trust model (this script runs as ROOT under systemd and then runs install.sh
# from whatever it checks out, so what it accepts IS the host's root of trust):
#   1. Only a release tag whose commit is reachable from origin/$UPDATE_BRANCH is
#      accepted, and never one that would move the checkout backwards.
#   2. Trust-on-first-use pinning: the first commit seen for a tag is recorded in
#      $NETGEO_STATE_DIR/tag-pins (root-only). If that tag later points at a
#      different commit (retag attack) the update is refused. To accept a
#      legitimate re-release, delete that line by hand after reviewing it.
#   3. If a keyring exists (default /etc/netgeo/update-keyring.gpg, or
#      $NETGEO_UPDATE_KEYRING) the tag MUST carry a valid signature from a key in
#      it (git verify-tag) — unsigned tags and the branch fallback are refused.
#      No keyring => rules 1+2 only (signing keys are a founder decision).
#   4. Nothing is ever sourced from, or trusted out of, the container-writable
#      dir ($NETGEO_STATE_DIR/shared): install.env is parsed against an allow-list
#      of KEY=VALUE pairs, install.flags against an allow-list of flags, and the
#      trigger file's CONTENT is ignored (only its existence matters).
#
# Env:
#   GITHUB_REPO          owner/name to compare releases against (default: NetGeo-Network-Simmulation/netgeo)
#   UPDATE_BRANCH        branch tags must be reachable from / fast-forwarded (default: main)
#   UPDATE_TRIGGER_FILE  sentinel written by the backend (default: $NETGEO_STATE_DIR/shared/update.request)
#   UPDATE_STATUS_FILE   progress file the UI reads      (default: $NETGEO_STATE_DIR/shared/update.status)
#   NETGEO_STATE_DIR     root-owned state dir: install.env, install.flags, tag-pins (default: /var/lib/netgeo)
#   NETGEO_UPDATE_KEYRING  GPG keyring of release-signing keys (default: /etc/netgeo/update-keyring.gpg)
#   NETGEO_ALLOW_DOWNGRADE=1  permit an explicit move to an older release
#   NETGEO_INSTALL_FLAGS install.sh flags to reuse (e.g. "--prod"); overrides the
#                        persisted $NETGEO_STATE_DIR/install.flags from install time.
#
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# The watcher runs as root while the repo is owned by the deploy user, so Git's
# "dubious ownership" guard aborts fetch/checkout ("detected dubious ownership").
# Trust this repo for EVERY git call via env — independent of $HOME / --global,
# which is unreliable under systemd (HOME may be unset, so `git config --global`
# silently no-ops). GIT_CONFIG_* is honoured by every git invocation.
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0="safe.directory"
export GIT_CONFIG_VALUE_0="$REPO_DIR"

GITHUB_REPO="${GITHUB_REPO:-NetGeo-Network-Simmulation/netgeo}"
UPDATE_BRANCH="${UPDATE_BRANCH:-main}"
STATE_DIR="${NETGEO_STATE_DIR:-/var/lib/netgeo}"
# Container-writable share (mounted as /var/lib/netgeo in the backend). Data only.
SHARED_DIR="${NETGEO_SHARED_DIR:-${STATE_DIR}/shared}"
UPDATE_TRIGGER_FILE="${UPDATE_TRIGGER_FILE:-${SHARED_DIR}/update.request}"
UPDATE_STATUS_FILE="${UPDATE_STATUS_FILE:-${SHARED_DIR}/update.status}"
PIN_FILE="${STATE_DIR}/tag-pins"
KEYRING="${NETGEO_UPDATE_KEYRING:-/etc/netgeo/update-keyring.gpg}"
# Quarantine namespace: remote tags are fetched here, never into refs/tags, so a
# re-pointed upstream tag cannot overwrite a local one and --force is not needed.
FETCHED_TAGS="refs/netgeo-fetched-tags"

log() { printf '[self-update] %s\n' "$*" >&2; }

status() { # state, message — atomic replace (mv does not follow a planted symlink)
  local dir tmp line
  line="$(printf '{"state":"%s","message":"%s","at":%s}' "$1" "${2:-}" "$(date +%s)")"
  dir="$(dirname "$UPDATE_STATUS_FILE")"
  [ -d "$dir" ] || mkdir -p "$dir" 2>/dev/null || return 0
  tmp="$(mktemp "${dir}/.status.XXXXXX" 2>/dev/null)" || return 0
  if printf '%s\n' "$line" > "$tmp" && chmod 644 "$tmp" && mv -f "$tmp" "$UPDATE_STATUS_FILE"; then :; else rm -f "$tmp"; fi
}

# refuse: report, log, and make the caller fail (callers use `|| return 1`).
refuse() { status "error" "$1"; log "REFUSED: $1"; return 1; }

# Root-only trust anchors must be owned by root and not writable by group/other
# (checked only when we really are root; a non-root run owns its own scratch dir).
trusted_path() { # path
  [ "$(id -u)" -eq 0 ] || return 0
  local st; st="$(stat -c '%u %a' "$1" 2>/dev/null)" || return 1
  [ "${st%% *}" = "0" ] && [ $(( 0${st##* } & 0022 )) -eq 0 ]
}

check_state_dir() {
  if [ ! -d "$STATE_DIR" ]; then
    { mkdir -p "$STATE_DIR" && chmod 0700 "$STATE_DIR"; } 2>/dev/null || { refuse "cannot create state dir ${STATE_DIR}"; return 1; }
  fi
  if ! trusted_path "$STATE_DIR"; then
    refuse "state dir ${STATE_DIR} is not root-owned/0700 — re-run install.sh to repair it"; return 1
  fi
  if [ "$(id -u)" -ne 0 ] && [ ! -w "$STATE_DIR" ]; then
    refuse "cannot write ${STATE_DIR} — run with sudo"; return 1
  fi
}

valid_tag() { [[ "$1" =~ ^v?[0-9]+(\.[0-9]+){0,4}([-+.][A-Za-z0-9._-]+)?$ ]]; }

latest_tag() {
  # Newest release tag from GitHub; empty on failure. UNTRUSTED input: it only
  # selects *which* tag to evaluate — every rule below still applies to it.
  local t
  t="$(curl -fsSL -H 'Accept: application/vnd.github+json' \
    "https://api.github.com/repos/${GITHUB_REPO}/releases/latest" 2>/dev/null \
    | sed -n 's/.*"tag_name":[[:space:]]*"\([^"]*\)".*/\1/p' | head -n1)"
  if [ -n "$t" ] && valid_tag "$t"; then printf '%s\n' "$t"; fi
}

# Flags to pass to install.sh — the persisted set from the original install,
# overridable via NETGEO_INSTALL_FLAGS. Empty (dev gateway) by default.
# Every token must be a known install.sh flag; anything else is dropped.
install_flags() {
  local raw="" f out=""
  if [ -n "${NETGEO_INSTALL_FLAGS:-}" ]; then raw="$NETGEO_INSTALL_FLAGS"
  elif [ -f "${STATE_DIR}/install.flags" ]; then raw="$(cat "${STATE_DIR}/install.flags")"; fi
  for f in $raw; do
    case "$f" in
      --prod|--tailscale|--public|--rebuild|--no-build|--no-updater) out="${out:+$out }$f" ;;
      *) log "ignoring unknown install flag: ${f}" ;;
    esac
  done
  printf '%s\n' "$out"
}

# Re-apply the install-time environment (HTTP_PORT, PUBLIC_HOST/IP) WITHOUT
# sourcing the file: only allow-listed keys with plain host/port-ish values.
load_install_env() {
  [ -f "${STATE_DIR}/install.env" ] || return 0
  local line k v
  while IFS= read -r line || [ -n "$line" ]; do
    [[ "$line" =~ ^(HTTP_PORT|PUBLIC_HOST|PUBLIC_IP)=([A-Za-z0-9._:-]*)$ ]] || continue
    k="${BASH_REMATCH[1]}"; v="${BASH_REMATCH[2]}"
    export "$k=$v"
  done < "${STATE_DIR}/install.env"
}

do_check() {
  local current latest
  current="$(git -C "$REPO_DIR" describe --tags --abbrev=0 2>/dev/null || echo "unknown")"
  latest="$(latest_tag || true)"
  printf 'current=%s latest=%s\n' "$current" "${latest:-<unreachable>}"
}

# --- trust-on-first-use tag pins -------------------------------------------
pin_lookup() { # tag -> pinned commit (empty if none)
  [ -f "$PIN_FILE" ] || return 0
  awk -v t="$1" '$1==t {print $2; exit}' "$PIN_FILE"
}

pin_record() { # tag commit
  local tmp; tmp="$(mktemp "${PIN_FILE}.XXXXXX")" || return 1
  { if [ -f "$PIN_FILE" ]; then cat "$PIN_FILE"; fi; printf '%s %s\n' "$1" "$2"; } > "$tmp"
  if chmod 600 "$tmp" && mv -f "$tmp" "$PIN_FILE"; then return 0; fi
  rm -f "$tmp"; return 1
}

# --- signature policy ------------------------------------------------------
signing_required() {
  if [ -e "$KEYRING" ]; then return 0; fi
  if [ -n "${NETGEO_UPDATE_KEYRING:-}" ]; then return 0; fi   # explicit but missing => fail closed
  return 1
}

verify_signature() { # fetched-ref
  local ref="$1" gh rc=0
  [ -f "$KEYRING" ] || { refuse "signing keyring ${KEYRING} configured but missing"; return 1; }
  trusted_path "$KEYRING" || { refuse "keyring ${KEYRING} must be root-owned and not group/world-writable"; return 1; }
  command -v gpg >/dev/null 2>&1 || { refuse "gpg not installed — cannot verify release signature"; return 1; }
  [ "$(git cat-file -t "$ref" 2>/dev/null)" = "tag" ] \
    || { refuse "release tag is not an annotated/signed tag"; return 1; }
  gh="$(mktemp -d)"; chmod 700 "$gh"
  GNUPGHOME="$gh" gpg --batch --quiet --import "$KEYRING" >/dev/null 2>&1 || rc=$?
  if [ "$rc" -eq 0 ]; then GNUPGHOME="$gh" git verify-tag "$ref" >/dev/null 2>&1 || rc=$?; fi
  rm -rf "$gh"
  [ "$rc" -eq 0 ] || { refuse "release tag signature is missing or not made by a trusted key"; return 1; }
}

# Pull latest source. Echoes the resolved tag/branch on stdout (logs go to stderr
# so the caller can capture the value cleanly).
fetch_source() {
  cd "$REPO_DIR"
  check_state_dir || return 1

  status "updating" "Fetching latest source"
  log "Fetching from origin…"
  # Branch into refs/remotes, tags into a quarantine namespace (see FETCHED_TAGS).
  if ! git fetch --prune origin \
        "+refs/heads/${UPDATE_BRANCH}:refs/remotes/origin/${UPDATE_BRANCH}" \
        "+refs/tags/*:${FETCHED_TAGS}/*" >&2; then
    status "error" "git fetch failed — check network / credentials"; return 1
  fi
  local origin_ref="refs/remotes/origin/${UPDATE_BRANCH}"

  local tag commit ref head pinned
  tag="$(latest_tag 2>/dev/null || true)"
  ref="${FETCHED_TAGS}/${tag}"
  if [ -n "${tag:-}" ] && commit="$(git rev-parse -q --verify "${ref}^{commit}" 2>/dev/null)"; then
    # (1) must be part of the mainline history
    git merge-base --is-ancestor "$commit" "$origin_ref" \
      || { refuse "tag ${tag} (${commit:0:12}) is not reachable from origin/${UPDATE_BRANCH}"; return 1; }
    # (1b) no silent rollback to an older release
    head="$(git rev-parse HEAD)"
    if [ "$commit" != "$head" ] && git merge-base --is-ancestor "$commit" "$head" \
       && [ "${NETGEO_ALLOW_DOWNGRADE:-0}" != "1" ]; then
      refuse "tag ${tag} is older than the installed version (set NETGEO_ALLOW_DOWNGRADE=1 to force)"; return 1
    fi
    # (2) trust-on-first-use pin
    pinned="$(pin_lookup "$tag")"
    if [ -n "$pinned" ] && [ "$pinned" != "$commit" ]; then
      refuse "tag ${tag} was pinned to ${pinned:0:12} but now points to ${commit:0:12} (retag?) — not updating"; return 1
    fi
    # (3) signature, when a keyring is provisioned
    if signing_required; then verify_signature "$ref" || return 1
    else log "no signing keyring (${KEYRING}); relying on mainline-reachability + tag pin only"; fi
    [ -n "$pinned" ] || pin_record "$tag" "$commit" || { refuse "cannot record tag pin in ${PIN_FILE}"; return 1; }
    log "Checking out release ${tag} (${commit:0:12})"
    # Detach onto the verified commit id, not the (movable) tag name, then give
    # `git describe` a local tag to find.
    git checkout -q --detach "$commit" >&2
    git update-ref "refs/tags/${tag}" "$commit"
    echo "$tag"
  else
    if signing_required; then
      refuse "no verifiable signed release tag available; branch fast-forward is disabled while a signing keyring is configured"; return 1
    fi
    log "No release tag reachable; fast-forwarding ${UPDATE_BRANCH}"
    git checkout -q "${UPDATE_BRANCH}" >&2
    git merge --ff-only "origin/${UPDATE_BRANCH}" >&2
    echo "$UPDATE_BRANCH"
  fi
}

do_apply() {
  local tag flags
  tag="$(fetch_source)" || return 1
  flags="$(install_flags)"

  # Re-apply the install-time environment so the rebuild matches the original
  # deployment, not install.sh's defaults (parsed, never sourced).
  load_install_env

  status "rebuilding" "Rebuilding & restarting the NetGeo stack"
  log "Reinstalling via install.sh ${flags}…"
  # install.sh is the canonical "build + start" entrypoint: it selects the right
  # compose files (dev gateway vs --prod), env, ports and firewall rules, then
  # rebuilds the images and recreates the containers — a full reinstall.
  # NETGEO_SKIP_WATCHER=1: don't let the re-run re-install/restart THIS watcher
  # service (it would kill the in-progress update). The watcher is already set up.
  # $flags is a validated allow-list of install.sh flags (see install_flags).
  # shellcheck disable=SC2086
  if ! NETGEO_SKIP_WATCHER=1 bash "$REPO_DIR/install.sh" $flags >&2; then
    status "error" "install.sh failed — see logs"; return 1
  fi

  status "done" "Updated to ${tag} and restarted"
  log "Update complete."
  rm -f "$UPDATE_TRIGGER_FILE" 2>/dev/null || true
}

do_watch() {
  log "Watching ${UPDATE_TRIGGER_FILE} for update requests… (Ctrl-C to stop)"
  while true; do
    # Existence only: the file lives in a container-writable dir, so its content
    # is never read or trusted.
    if [ -e "$UPDATE_TRIGGER_FILE" ] || [ -L "$UPDATE_TRIGGER_FILE" ]; then
      log "Trigger detected."
      if ! do_apply; then
        # refuse()/status already set a specific message; keep it.
        grep -qs '"state":"error"' "$UPDATE_STATUS_FILE" || status "error" "Update failed — see logs"
        # Consume the trigger so a persistent failure doesn't loop every cycle.
        mv -f "$UPDATE_TRIGGER_FILE" "${UPDATE_TRIGGER_FILE}.failed" 2>/dev/null \
          || rm -f "$UPDATE_TRIGGER_FILE" 2>/dev/null || true
      fi
    fi
    sleep "${NETGEO_WATCH_INTERVAL:-15}"
  done
}

case "${1:---apply}" in
  --check) do_check ;;
  --apply) do_apply ;;
  --watch) do_watch ;;
  *) echo "usage: $0 [--check|--apply|--watch]" >&2; exit 2 ;;
esac
