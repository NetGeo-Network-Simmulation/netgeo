#!/usr/bin/env bash
#
# Create the NetGeo release-signing GPG key (free, one-time, run by the maintainer).
#
#   scripts/release/create-release-key.sh
#
# What it does
#   * generates a NEW ed25519 sign-only key (no expiry; revoke instead of expire,
#     because installed hosts pin this key in /etc/netgeo/update-keyring.gpg)
#   * YOU type the passphrase, in gpg's own pinentry prompt. This script never
#     sees, stores, or passes it anywhere.
#   * exports the PUBLIC key to packaging/keys/netgeo-release.asc (+ .fpr)
#   * writes a revocation certificate OUTSIDE the repo (default ~/netgeo-release-revoke-<fpr>.asc)
#   * prints backup + next-step instructions
#
# What it never does: delete, modify, export or touch any existing key. It only
# ADDS one key to the keyring in $GNUPGHOME (default ~/.gnupg). If a key with
# the same user id already exists it stops.
#
# Env (all optional):
#   NETGEO_RELEASE_UID   user id   (default: "NetGeo Release Signing <muhammadsuryaragasin@gmail.com>")
#   NETGEO_REVOKE_OUT    where to write the revocation certificate
#   GNUPGHOME            gpg home (default ~/.gnupg)
#   NETGEO_KEYGEN_TEST_BATCH=1
#                        NON-interactive, EMPTY passphrase. Only for tests, and only
#                        honoured when GNUPGHOME points at a throwaway dir (never ~/.gnupg).
#
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT_DIR="${NETGEO_KEYS_OUT_DIR:-${REPO_DIR}/packaging/keys}"
PUB="${OUT_DIR}/netgeo-release.asc"
FPRFILE="${OUT_DIR}/netgeo-release.fpr"
UID_STR="${NETGEO_RELEASE_UID:-NetGeo Release Signing <muhammadsuryaragasin@gmail.com>}"
TEST_BATCH="${NETGEO_KEYGEN_TEST_BATCH:-0}"

die() { printf 'error: %s\n' "$*" >&2; exit 1; }

command -v gpg >/dev/null 2>&1 || die "gpg is not installed"

if [ "$TEST_BATCH" = "1" ]; then
  [ -n "${GNUPGHOME:-}" ] || die "test mode needs GNUPGHOME set to a throwaway dir"
  case "$(cd "$GNUPGHOME" 2>/dev/null && pwd)" in
    "$HOME/.gnupg"|"$HOME/.gnupg/") die "test mode refuses the real ~/.gnupg" ;;
  esac
else
  [ -t 0 ] && [ -t 1 ] || die "this script is interactive (you type the passphrase); run it in a terminal"
fi

[ ! -e "$PUB" ] || die "${PUB} already exists; refusing to overwrite. Remove it deliberately if you are rotating the key."

# An existing key with this uid => stop (never create a lookalike next to a live key).
if gpg --batch --list-secret-keys --with-colons "$UID_STR" >/dev/null 2>&1; then
  die "a secret key for '${UID_STR}' already exists in this keyring. Nothing was changed."
fi

echo "Creating ed25519 sign-only key for: ${UID_STR}"
if [ "$TEST_BATCH" = "1" ]; then
  gpg --batch --quiet --passphrase '' --quick-generate-key "$UID_STR" ed25519 sign never
else
  echo "gpg will now ask you for a passphrase. Choose a long one and store it in your password manager."
  gpg --quick-generate-key "$UID_STR" ed25519 sign never
fi

FPR="$(gpg --batch --list-secret-keys --with-colons "$UID_STR" | awk -F: '/^fpr:/{print $10; exit}')"
[ -n "$FPR" ] || die "key was created but its fingerprint could not be read"

mkdir -p "$OUT_DIR"
gpg --batch --armor --export "$FPR" > "$PUB"
printf '%s\n' "$FPR" > "$FPRFILE"

REVOKE="${NETGEO_REVOKE_OUT:-$HOME/netgeo-release-revoke-${FPR: -16}.asc}"
if [ "$TEST_BATCH" = "1" ]; then
  echo "(test mode: revocation certificate skipped)"
else
  echo
  echo "Now creating the revocation certificate (answer y, reason 0 'No reason specified', empty description, y)."
  gpg --yes --output "$REVOKE" --gen-revoke "$FPR" || echo "warning: revocation certificate was NOT created; run:  gpg --output <file> --gen-revoke ${FPR}" >&2
fi
[ ! -f "$REVOKE" ] || chmod 600 "$REVOKE"

[ -f "$REVOKE" ] || REVOKE="(not created)"
cat <<EOF

================================================================
 NetGeo release key created
================================================================
 Fingerprint : ${FPR}
 Public key  : ${PUB}
 Fingerprint : ${FPRFILE}
 Revocation  : ${REVOKE}   (keep OFFLINE, never in the repo)

 1. BACK UP the secret key now (it exists only in ${GNUPGHOME:-~/.gnupg}):
      gpg --export-secret-keys --armor ${FPR} > netgeo-release-secret.asc
    Store that file + the passphrase on offline media (encrypted USB / password
    manager attachment). Copy the revocation certificate next to it.
    Losing the key means installed hosts must be re-keyed by hand.

 2. Commit the PUBLIC key (safe to publish):
      git add packaging/keys/netgeo-release.asc packaging/keys/netgeo-release.fpr
      git commit -m "chore(release): add release signing public key"

 3. Tell git which key signs tags (this repo only):
      git config user.signingkey ${FPR}
    Optionally upload the public key to your GitHub account (Settings > SSH and
    GPG keys) so GitHub shows 'Verified' on signed tags.

 4. Publish the fingerprint out-of-band too (README / signing policy page) so
    users can compare it to the file in the repo.

 Then sign releases with scripts/release/sign-release.sh (tag, then sums).
 Note: once install.sh installs this key on a host, the in-app updater accepts
 ONLY signed tags there.
================================================================
EOF
