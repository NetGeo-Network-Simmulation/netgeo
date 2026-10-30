#!/usr/bin/env python3
"""Fail if a tracked path is outside scripts/repo_allowlist.txt, matches a deny rule,
is tracked-but-ignored, or if the root .gitignore drifts from the allowlist."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "scripts" / "repo_allowlist.txt"


def glob_re(pat: str) -> re.Pattern:
    dir_only = pat.endswith("/")
    pat = pat.rstrip("/")
    anchored = pat.startswith("/") or "/" in pat
    pat = pat.lstrip("/")
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out += "(?:.*/)?"; i += 3
        elif pat.startswith("**", i):
            out += ".*"; i += 2
        elif pat[i] == "*":
            out += "[^/]*"; i += 1
        elif pat[i] == "?":
            out += "[^/]"; i += 1
        else:
            out += re.escape(pat[i]); i += 1
    return re.compile(("^" if anchored else "^(?:.*/)?") + out + ("/.*$" if dir_only else "(?:/.*)?$"))


def load():
    allow, deny = [], []
    for line in RULES.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        kind, pat, *exc = line.split()
        if kind == "allow":
            allow.append(pat)
        elif kind == "deny":
            deny.append((pat, [e[1:] for e in exc]))
        else:
            raise SystemExit(f"{RULES}: bad rule {line!r}")
    return allow, deny


def probe(pat: str) -> str:
    """A concrete path the pattern matches."""
    p = pat.lstrip("/")
    if p.endswith("/"):
        p += "x"
    return p.replace("**", "x/x").replace("*", "x").replace("?", "x")


def git(*args, ok=(0,)):
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if r.returncode not in ok:
        raise SystemExit(f"git {' '.join(args)} failed: {r.stderr}")
    return r


def violations() -> list[str]:
    allow, deny = load()
    allow_re = [glob_re(a) for a in allow]
    deny_re = [(p, glob_re(p), [glob_re(e) for e in ex]) for p, ex in deny]
    bad = []
    for path in git("ls-files", "-z").stdout.split("\0"):
        if not path:
            continue
        if not any(r.match(path) for r in allow_re):
            bad.append(f"outside allowlist: {path}")
        for p, r, ex in deny_re:
            if r.match(path) and not any(e.match(path) for e in ex):
                bad.append(f"matches deny '{p}': {path}")
    for path in git("ls-files", "-ci", "--exclude-standard").stdout.split("\n"):
        if path:
            bad.append(f"tracked but ignored by .gitignore: {path}")
    # .gitignore must mirror the rules: allowed probes pass, denied probes and unlisted paths are ignored.
    def ignored(path):
        return git("check-ignore", "-q", "--no-index", "--", path, ok=(0, 1)).returncode == 0
    for a in allow:
        if ignored(probe(a)):
            bad.append(f".gitignore ignores allowlisted '{a}' (probe {probe(a)})")
    for p, ex in deny:
        if not ignored(probe(p)):
            bad.append(f".gitignore does not ignore denied '{p}' (probe {probe(p)})")
    if not ignored("zz-unlisted-top-level/file.txt"):
        bad.append(".gitignore does not start with a '/*' deny-all")
    return bad


if __name__ == "__main__":
    v = violations()
    for line in v:
        print(line)
    print("repo allowlist: FAIL" if v else "repo allowlist: ok")
    sys.exit(1 if v else 0)
