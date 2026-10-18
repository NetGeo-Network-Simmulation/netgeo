*Indonesian version: [SECURITY.md](SECURITY.md)*

# Security Policy

## Supported versions

Only `main` (the latest release) is supported. There's no backporting to
old tags — this project has a single maintainer, so the fastest path to a
fix is updating to the latest commit/tag.

## Reporting a vulnerability

**Don't open a public issue for a real security vulnerability** — that
tips off an attacker before a fix exists.

Preferred: GitHub [private vulnerability reporting](https://github.com/NetGeo-Network-Simmulation/netgeo/security/advisories/new)
(the **Security** tab on the repo → **Report a vulnerability**).

Alternative, if you can't use GitHub: email
**`<SECURITY-CONTACT: maintainer must fill in before publishing>`**.
Encrypted mail: **`<PGP-KEY-OR-"not offered": maintainer must fill in>`**.

Please include:

- affected version and install form (native, headless, Docker);
- reproduction steps or a proof of concept, and the impact you expect;
- whether it is already public, and whether you want to be credited.

## In scope

The backend API and authentication, the WebSocket and console channels, the
simulation/emulation lab runtime (container and Podman handling, BYOI), the
in-app updater and installers/packaging, project archive and device-pack
import (path traversal, unsafe parsing), and secrets handling.

## Out of scope

- Vulnerabilities in a third-party dependency with no NetGeo-specific impact
  (report upstream; tell us if a pinned version needs bumping).
- Weaknesses that exist only in a deployment you misconfigured (default
  secrets left in place, instance exposed to the internet without a
  reverse proxy or TLS).
- Testing against instances you don't own, social engineering, physical
  attacks, and denial of service by sheer volume.

## Response expectations

This is a single-maintainer project (not a corporate team), so there's no
formal SLA. Targets, not promises: acknowledgment within about a week; a
fix or mitigation timeline once the issue is confirmed, depending on
severity and available time; coordinated disclosure, by default after a
fix is released or 90 days after the report, whichever comes first. If
there's no response within 2 weeks, follow up via a regular issue without
sensitive details ("I filed advisory on date X, no response yet").
