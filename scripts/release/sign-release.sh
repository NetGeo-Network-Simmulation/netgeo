#!/usr/bin/env bash
#
# NetGeo release signing helper (free GPG signing; run by the maintainer).
#
#   scripts/release/sign-release.sh tag  vX.Y.Z [<commit>]   # BEFORE pushing the tag
#   scripts/release/sign-release.sh sums vX.Y.Z [--verify-assets] [--upload]  # AFTER CI built the release
#
# Release flow (the CI build is triggered by the tag push):
#   1. make sure the commit is on origin/main, then
#        scripts/release/sign-release.sh tag v1.2.126 [<commit>]     # git tag -s (annotated + signed)
#        git push origin v1.2.126                                    # you push; this script never does
#   2. CI builds, the Windows installer gets signed by SignPath (you approve), and a
#      GitHub Release with SHA256SUMS is created.
#   3.   scripts/release/sign-release.sh sums v1.2.126 [--verify-assets] [--upload]
#      downloads SHA256SUMS, shows it, detach-signs it (SHA256SUMS.asc), verifies the
#      signature against the public key committed in packaging/keys/, and (only with
#      --upload, needs the GitHub CLI `gh` logged in) attaches the .asc to the release.
#
# The in-app updater (scripts/self-update.sh) verifies the TAG (git verify-tag);
# users of downloaded Linux artifacts verify SHA256SUMS.asc + sha256sum -c.
#
# Env:
#   NETGEO_SIGNING_KEY   key fingerprint to sign with (default: packaging/keys/netgeo-release.fpr)
#   GITHUB_REPO          owner/name (default: derived from `git remote origin`, else NetGeo-Network-Simmulation/netgeo)
#   GITHUB_TOKEN         optional, for downloading from a private repo
#   NETGEO_RELEASE_DOWNLOAD_BASE  override the asset base URL (mirrors/tests; default GitHub releases/download/<tag>)
#   NETGEO_SIGN_OUT_DIR  where SHA256SUMS(.asc) are written (default: ./release-<tag>)
#
# You enter your key passphrase in gpg's own prompt; this script never handles it.
#
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PUBKEY="${NETGEO_PUBKEY:-${REPO_DIR}/packaging/keys/netgeo-release.asc}"
FPRFILE="${NETGEO_FPRFILE:-${REPO_DIR}/packaging/keys/netgeo-release.fpr}"

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
usage() { sed -n '3,28p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

[ $# -ge 2 ] || { [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] && usage 0; usage 1; }
MODE="$1"; TAG="$2"; shift 2
[[ "$TAG" =~ ^v[0-9]+(\.[0-9]+){1,4}([-+.][A-Za-z0-9._-]+)?$ ]] || die "tag '${TAG}' does not look like a release tag (vX.Y.Z)"
command -v gpg >/dev/null 2>&1 || die "gpg is not installed"
[ -f "$PUBKEY" ] || die "public key ${PUBKEY} missing - run scripts/release/create-release-key.sh first and commit its output"

KEY="${NETGEO_SIGNING_KEY:-}"
[ -n "$KEY" ] || { [ -f "$FPRFILE" ] && KEY="$(tr -d '[:space:]' < "$FPRFILE")"; }
[ -n "$KEY" ] || die "no signing key: set NETGEO_SIGNING_KEY or provide ${FPRFILE}"

# The key we sign with must be the one published in the repo; otherwise the
# installed keyring would reject what we sign.
repo_fpr() {
  local h; h="$(mktemp -d)"; chmod 700 "$h"
  GNUPGHOME="$h" gpg --batch --quiet --import "$PUBKEY" 2>/dev/null
  GNUPGHOME="$h" gpg --batch --list-keys --with-colons 2>/dev/null | awk -F: '/^fpr:/{print $10}'
  rm -rf "$h"
}
repo_fpr | grep -qx "${KEY^^}" || die "signing key ${KEY} is not in ${PUBKEY} (published key and signing key differ)"

repo_slug() {
  if [ -n "${GITHUB_REPO:-}" ]; then printf '%s\n' "$GITHUB_REPO"; return; fi
  local url; url="$(git -C "$REPO_DIR" remote get-url origin 2>/dev/null || true)"
  url="${url%.git}"; url="${url#*github.com[:/]}"
  if [[ "$url" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then printf '%s\n' "$url"; else printf 'NetGeo-Network-Simmulation/netgeo\n'; fi
}

fetch() { # url dest
  local auth=()
  [ -z "${GITHUB_TOKEN:-}" ] || auth=(-H "Authorization: Bearer ${GITHUB_TOKEN}")
  curl -fsSL "${auth[@]}" -o "$2" "$1"
}

do_tag() {
  local commit="${1:-HEAD}" sha
  cd "$REPO_DIR"
  sha="$(git rev-parse --verify "${commit}^{commit}")" || die "unknown commit ${commit}"
  git rev-parse -q --verify "refs/tags/${TAG}" >/dev/null && die "tag ${TAG} already exists locally (never re-tag a published release)"
  git tag -s -u "$KEY" -m "NetGeo ${TAG}" "$TAG" "$sha"
  git verify-tag "$TAG" 2>&1 | sed 's/^/  /'
  echo "Signed tag ${TAG} -> ${sha}"
  echo "Next (you run it):  git push origin ${TAG}"
}

do_sums() {
  local verify_assets=0 upload=0 a repo base out
  for a in "$@"; do case "$a" in
    --verify-assets) verify_assets=1 ;; --upload) upload=1 ;; *) die "unknown option $a" ;;
  esac; done
  command -v curl >/dev/null 2>&1 || die "curl is required"
  repo="$(repo_slug)"; base="${NETGEO_RELEASE_DOWNLOAD_BASE:-https://github.com/${repo}/releases/download/${TAG}}"
  out="${NETGEO_SIGN_OUT_DIR:-${PWD}/release-${TAG}}"
  mkdir -p "$out"; chmod 700 "$out"
  fetch "${base}/SHA256SUMS" "${out}/SHA256SUMS" || die "cannot download ${base}/SHA256SUMS (is the release published?)"

  echo "---- SHA256SUMS of ${repo} ${TAG} ----"; cat "${out}/SHA256SUMS"; echo "--------------------------------------"
  if [ "$verify_assets" = 1 ]; then
    local name
    while read -r _ name; do
      name="${name#\*}"
      [[ "$name" =~ ^[A-Za-z0-9._+-]+$ ]] || die "unexpected file name in SHA256SUMS: ${name}"
      fetch "${base}/${name}" "${out}/${name}" || die "cannot download ${name}"
    done < "${out}/SHA256SUMS"
    (cd "$out" && sha256sum -c SHA256SUMS) || die "asset hashes do not match SHA256SUMS - NOT signing"
  fi
  if [ -t 0 ]; then
    read -r -p "Sign exactly this SHA256SUMS with key ${KEY: -16}? [y/N] " a
    [ "$a" = "y" ] || [ "$a" = "Y" ] || die "aborted"
  fi

  rm -f "${out}/SHA256SUMS.asc"
  gpg --local-user "$KEY" --armor --detach-sign --output "${out}/SHA256SUMS.asc" "${out}/SHA256SUMS"

  # Verify against ONLY the published public key (proves the repo key matches what we signed with).
  local h; h="$(mktemp -d)"; chmod 700 "$h"
  GNUPGHOME="$h" gpg --batch --quiet --import "$PUBKEY" 2>/dev/null
  if GNUPGHOME="$h" gpg --batch --verify "${out}/SHA256SUMS.asc" "${out}/SHA256SUMS" 2>&1 | sed 's/^/  /'; then :; fi
  GNUPGHOME="$h" gpg --batch --status-fd 1 --verify "${out}/SHA256SUMS.asc" "${out}/SHA256SUMS" 2>/dev/null | grep -q '^\[GNUPG:\] VALIDSIG' \
    || { rm -rf "$h"; die "signature verification against ${PUBKEY} FAILED"; }
  rm -rf "$h"
  echo "Signed + verified: ${out}/SHA256SUMS.asc"

  if [ "$upload" = 1 ]; then
    command -v gh >/dev/null 2>&1 || die "--upload needs the GitHub CLI (gh); or attach the file by hand in the release page"
    gh release upload "$TAG" "${out}/SHA256SUMS.asc" --repo "$repo" --clobber
    echo "Uploaded SHA256SUMS.asc to ${repo} ${TAG}"
  else
    echo "Attach ${out}/SHA256SUMS.asc to the release page (or re-run with --upload)."
  fi
}

case "$MODE" in
  tag)  do_tag "$@" ;;
  sums) do_sums "$@" ;;
  *)    usage 1 ;;
esac
