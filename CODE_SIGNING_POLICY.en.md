*Indonesian version: [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md)*

# NetGeo code signing policy

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org)

This page says what NetGeo signs, who is allowed to approve a signature, how releases are
built, and what the program sends over the network. It is linked from the project home page
(README) and from every release page.

## 1. Scope

| Artifact | Signed with | How to verify |
|---|---|---|
| Windows installer `netgeo_<version>_windows_<arch>.exe` | Authenticode, certificate issued by SignPath Foundation, signing service SignPath.io | File properties > Digital Signatures, or `Get-AuthenticodeSignature` |
| Git release tags `v*` | OpenPGP (ed25519) release key of the maintainer | `git verify-tag <tag>` with the public key in `packaging/keys/netgeo-release.asc` |
| Linux artifacts (AppImage, `.deb`, `.rpm`, tarball) and the Windows installer's hash | `SHA256SUMS` attached to the release, plus detached signature `SHA256SUMS.asc` (same OpenPGP key) | `gpg --verify SHA256SUMS.asc SHA256SUMS && sha256sum -c SHA256SUMS` |

Only binaries built from this repository by the public CI workflow
([`.github/workflows/desktop.yml`](.github/workflows/desktop.yml)) are submitted for signing.
Nothing is signed from a developer machine. The release key fingerprint is in
[`packaging/keys/netgeo-release.fpr`](packaging/keys/netgeo-release.fpr) (once the key is published).

NetGeo is licensed under the [Apache License 2.0](LICENSE). It is open-source software
without commercial dual licensing, and contains no proprietary components (see
[LEGAL.md](LEGAL.md) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).

## 2. Team roles

| Role | Person | Responsibility |
|---|---|---|
| Author | Muhammad Surya Ragasin ([@suryaex](https://github.com/suryaex)) | Writes and commits the code that gets built |
| Reviewer | Muhammad Surya Ragasin ([@suryaex](https://github.com/suryaex)) | Reviews changes before they land on `main` |
| Approver | Muhammad Surya Ragasin ([@suryaex](https://github.com/suryaex)) | Approves each signing request in SignPath and creates the signed release tag |

The project currently has a single maintainer who holds all three roles. When further
maintainers join, they are added here by name and the roles are separated where possible.
AI coding assistants used during development are tools operated by the maintainer. They are
not team members, hold no SignPath or signing-key access, and cannot approve a release.

Requirements for everyone in a role:

- Multi-factor authentication is mandatory on the SignPath account and on the GitHub account
  that owns the repository.
- The OpenPGP release key is protected by a passphrase known only to the maintainer; the
  secret key never lives in CI.

## 3. Release and approval process

1. The maintainer prepares the release on `main` and creates a **signed annotated tag**
   (`scripts/release/sign-release.sh tag vX.Y.Z`), then pushes it.
2. The tag push starts the public CI workflow. It builds the frontend and the desktop bundles
   from the tagged source, builds the Windows installer, and uploads it as an unsigned CI artifact.
3. The workflow submits that artifact to SignPath. The SignPath signing policy for releases
   requires **manual approval**; the Approver reviews that the request originates from the
   expected repository, tag and workflow run, then approves it.
4. SignPath returns the signed installer. CI verifies the Authenticode signature and aborts
   the release if it is not valid. When signing is configured, an unsigned installer is never
   published.
5. CI creates the GitHub release with all artifacts and `SHA256SUMS`.
6. The maintainer signs `SHA256SUMS` (`scripts/release/sign-release.sh sums vX.Y.Z`) and attaches
   `SHA256SUMS.asc`.

Installers carry product name "NetGeo" and the product version of the release in their file
metadata. The version comes from a single source (`APP_VERSION` in `backend/app/core/config.py`).

## 4. Privacy policy

NetGeo is a self-hosted application. It has no accounts with us, no telemetry, no analytics
and no crash reporting. The NetGeo project operates no server that receives data from the program.
The program sends nothing to other networked systems unless you request it: with the default
settings there are no outbound requests when the application starts or while it runs in the
background. The program contacts the third-party services below, and only these (verified in the source:
`backend/app/main.py` content-security policy, `frontend/src/config/`, `frontend/src/services/`,
`backend/app/services/`):

| When | Destination | What is sent |
|---|---|---|
| You open the map view and select a tile layer | `server.arcgisonline.com` (Esri World Imagery and World Hillshade), `*.tile.openstreetmap.org`, `*.tile.opentopomap.org` | Tile coordinates and your IP address; your browser/webview headers |
| You search for a place | `nominatim.openstreetmap.org` | Your search text and IP address |
| You import map features of an area | `overpass-api.de` | The bounding box of the area and your IP address |
| Terrain elevation or line-of-sight profiles are requested | `api.open-elevation.com` | The coordinates being queried and your IP address |
| Update check: you press "Check now" (menu-bar Updates button), or you turn on automatic checks, either when NetGeo asks once after the first start or in Settings > General (off by default; env `NETGEO_AUTO_UPDATE_CHECK` for server/headless installs), in which case on open and then every 24 hours | `api.github.com` (release/tags of the NetGeo repository) | The request (your server's IP address, user agent `netgeo-updater`); no usage data |
| You press "Update": the host updater | `github.com` (git fetch of the repository) and `api.github.com` | Git protocol requests from your host |
| You open the uplink panel of a cloud node | `1.1.1.1` port 53 (TCP reachability probe from the backend) | Only the TCP connection setup; no data |
| You start a lab that uses an open-source router image and it is not on the machine yet | `quay.io` (FRR image, pinned digest) via your local Podman | Standard container-registry pull |
| Windows installer, only if you choose "download from a URL I specify" for an offline map | The URL **you** type | A plain download request to that URL |

Content-security-policy also permits `*.basemaps.cartocdn.com`, but no code path requests it
at the moment. Offline maps (`.mbtiles`, local file) make the map view work without any of the
map-related requests. Project data, topologies and settings stay on your machine/server; the
application does not upload them anywhere. The third-party services have their own privacy
policies and usage terms (see [LEGAL.md](LEGAL.md) section 5).

## 5. Uninstalling

- **Windows:** Settings > Apps > Installed apps > NetGeo > Uninstall, or Start Menu > NetGeo >
  "Uninstall NetGeo". The installer is per-user (no administrator rights).
- **Linux:** `packaging/linux/uninstall.sh` for the tarball install; AppImage: delete the file;
  `.deb`: `sudo apt remove netgeo`; `.rpm`: `sudo dnf remove netgeo`. Server install: `./uninstall.sh`.

## 6. Reporting a problem

Security issues with the signing process: see [SECURITY.md](SECURITY.md). Everything else:
open an issue on the repository.

---

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org)
