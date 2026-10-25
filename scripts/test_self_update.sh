#!/usr/bin/env bash
#
# Offline regression test for scripts/self-update.sh trust rules. Builds a throwaway
# origin + deploy clone under a temp dir, fakes the GitHub "latest release" answer
# with a stub `curl`, and replaces install.sh with a marker stub. No network, no
# root, nothing outside the temp dir is touched.
#
#   bash scripts/test_self_update.sh
#
set -uo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
FAIL=0
ok()   { printf '  ok   %s\n' "$1"; }
bad()  { printf '  FAIL %s\n' "$1"; FAIL=1; }
expect() { # desc, want-rc(0|1), cmd...
  local d="$1" want="$2"; shift 2
  "$@" >"$T/out" 2>&1; local rc=$?
  if { [ "$want" = 0 ] && [ $rc -eq 0 ]; } || { [ "$want" = 1 ] && [ $rc -ne 0 ]; }; then ok "$d"; else bad "$d (rc=$rc)"; sed 's/^/       /' "$T/out"; fi
}

# fake curl: prints a GitHub-style release JSON for $FAKE_LATEST (nothing if unset)
mkdir -p "$T/bin"
cat > "$T/bin/curl" <<'E'
#!/bin/sh
[ -n "$FAKE_LATEST" ] && printf '{"tag_name": "%s"}\n' "$FAKE_LATEST"
exit 0
E
chmod +x "$T/bin/curl"; export PATH="$T/bin:$PATH"

git init -q --bare -b main "$T/origin.git"
git init -q -b main "$T/seed"; cd "$T/seed" || exit 1
mkdir scripts; cp "$SRC/scripts/self-update.sh" scripts/
printf '#!/bin/sh\necho "$@" > "$INSTALL_MARK"\nenv | grep -E "^(HTTP_PORT|PUBLIC_HOST)=" >> "$INSTALL_MARK"\nexit 0\n' > install.sh
commit() { echo "$1" >> f; git add -A; git commit -qm "$1"; }
commit c1; git tag -a v1.0.0 -m v1.0.0
commit c2; git tag -a v1.1.0 -m v1.1.0
git remote add origin "$T/origin.git"; git push -q origin main --tags

new_deploy() { # name, tag-to-sit-on
  git clone -q "$T/origin.git" "$T/$1"; git -C "$T/$1" checkout -q --detach "$2"
}
run() { # deploy-dir [latest-tag]  (rc = update result)
  FAKE_LATEST="${2:-}" NETGEO_STATE_DIR="$T/state" INSTALL_MARK="$T/mark" \
    bash "$T/$1/scripts/self-update.sh" --apply
}
head_of() { git -C "$T/$1" rev-parse HEAD; }
mkdir -p "$T/state/shared"; chmod 700 "$T/state"

echo "1. happy path + TOFU pin"
new_deploy d1 v1.0.0
expect "accepts v1.1.0" 0 run d1 v1.1.0
[ "$(head_of d1)" = "$(git -C "$T/seed" rev-parse v1.1.0^\{commit\})" ] && ok "checked out the tag commit" || bad "wrong checkout"
grep -q "^v1.1.0 $(git -C "$T/seed" rev-parse v1.1.0^\{commit\})$" "$T/state/tag-pins" && ok "pin recorded" || bad "pin missing"
[ -f "$T/mark" ] && ok "install.sh ran" || bad "install.sh did not run"

echo "2. retag attack (known tag moved to another commit)"
cd "$T/seed" || exit 1; PINNED="$(git rev-parse v1.1.0^\{commit\})"
commit evil; git tag -fa v1.1.0 -m moved >/dev/null; git push -q -f origin main v1.1.0
new_deploy d2 v1.0.0; rm -f "$T/mark"
expect "refuses moved v1.1.0" 1 run d2 v1.1.0
grep -q "pinned to" "$T/out" && ok "reason: pin mismatch" || bad "wrong reason"
[ ! -f "$T/mark" ] && [ "$(head_of d2)" = "$(git -C "$T/seed" rev-parse v1.0.0^\{commit\})" ] && ok "checkout untouched, install.sh not run" || bad "d2 was modified"
grep -q "state\":\"error" "$T/state/shared/update.status" && ok "status=error for the UI" || bad "no error status"
git tag -fa v1.1.0 "$PINNED" -m restore >/dev/null; git push -q -f origin v1.1.0; git reset -q --hard "$PINNED"; git push -q -f origin main

echo "3. tag not reachable from origin/main"
git checkout -q -b side; commit side-only; git tag -a v9.9.9 -m side; git push -q origin side v9.9.9; git checkout -q main
new_deploy d3 v1.0.0
expect "refuses side-branch tag" 1 run d3 v9.9.9
grep -q "not reachable" "$T/out" && ok "reason: not reachable" || bad "wrong reason"

echo "4. downgrade"
expect "refuses older tag" 1 run d1 v1.0.0
grep -q "older than" "$T/out" && ok "reason: older" || bad "wrong reason"

echo "5. hostile API answers"
for t in 'v1.0.0; touch /tmp/x' '--upload-pack=x' '../../x'; do
  expect "ignores tag name '$t'" 0 run d3 "$t"   # falls back to branch ff, never uses the name
done

echo "6. updater state is data, never code"
printf 'HTTP_PORT=8091\nPUBLIC_HOST=a.b.c\nHTTP_PORT=$(touch %s/pwn1)\nFOO=$(touch %s/pwn2)\nPATH=/evil\n' "$T" "$T" > "$T/state/install.env"
echo '--prod; touch '"$T"'/pwn3 --rebuild' > "$T/state/install.flags"
new_deploy d4 v1.0.0; rm -f "$T/mark"
expect "update runs" 0 run d4 v1.1.0
{ [ ! -e "$T/pwn1" ] && [ ! -e "$T/pwn2" ] && [ ! -e "$T/pwn3" ]; } && ok "no injected command executed" || bad "INJECTION"
grep -q "^HTTP_PORT=8091" "$T/mark" && grep -q "^PUBLIC_HOST=a.b.c" "$T/mark" && ok "allow-listed env applied" || bad "env not applied"
grep -qx -- "--rebuild" "$T/mark" && ok "flags filtered to the allow-list (only --rebuild survives)" || { bad "flags: $(head -1 "$T/mark")"; }
rm -f "$T/state/install.env" "$T/state/install.flags"

if command -v gpg >/dev/null 2>&1; then
  echo "7. signed releases (keyring present)"
  G="$T/gpg"; mkdir -m 700 "$G"; G2="$T/gpg2"; mkdir -m 700 "$G2"
  genkey() { GNUPGHOME="$1" gpg --batch --quiet --passphrase '' --quick-gen-key "$2" ed25519 sign never 2>/dev/null; }
  genkey "$G" "release <r@t>"; genkey "$G2" "mallory <m@t>"
  GNUPGHOME="$G" gpg --batch --export > "$T/keyring.gpg"
  cd "$T/seed" || exit 1
  KEY="$(GNUPGHOME="$G" gpg --list-keys --with-colons 2>/dev/null | awk -F: '/^fpr/{print $10; exit}')"
  KEY2="$(GNUPGHOME="$G2" gpg --list-keys --with-colons 2>/dev/null | awk -F: '/^fpr/{print $10; exit}')"
  commit c3; GNUPGHOME="$G" git -c user.signingkey="$KEY" tag -s v1.2.0 -m signed
  commit c4; git tag -a v1.2.1 -m unsigned
  commit c5; GNUPGHOME="$G2" git -c user.signingkey="$KEY2" tag -s v1.2.2 -m mallory
  git push -q origin main --tags
  export NETGEO_UPDATE_KEYRING="$T/keyring.gpg"
  new_deploy d5 v1.1.0; chmod 600 "$T/keyring.gpg"
  expect "accepts tag signed by keyring key" 0 run d5 v1.2.0
  new_deploy d6 v1.1.0
  expect "refuses unsigned (annotated) tag" 1 run d6 v1.2.1
  expect "refuses tag signed by an unknown key" 1 run d6 v1.2.2
  expect "refuses branch fallback while keyring set" 1 run d6 ""
  grep -q "branch fast-forward is disabled" "$T/out" && ok "reason: fallback disabled" || bad "wrong reason"
  NETGEO_UPDATE_KEYRING="$T/missing.gpg" expect "explicit-but-missing keyring fails closed" 1 run d6 v1.2.0
  unset NETGEO_UPDATE_KEYRING
  new_deploy d7 v1.1.0
  expect "no keyring => unsigned tag accepted (TOFU+reachability only)" 0 run d7 v1.2.1
else
  echo "7. SKIPPED (gpg not installed)"
fi

[ $FAIL -eq 0 ] && echo "ALL PASSED" || { echo "FAILURES"; exit 1; }
