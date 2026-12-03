# Arista cEOS-lab (bring your own image)

The `eos` container kind. You obtain the image from Arista under Arista's terms, import it into your rootless podman store,
register it (`POST /api/emulation/images`, kind `eos`, or Settings, Network OS) and accept the licence. NetGeo never
downloads, bundles or exports it.

**Untested:** no cEOS image was available in development. Environment, start command and port mapping follow containerlab's
cEOS page; the config push (`copy file: running-config`, `write memory`) follows Arista's CLI guide. The container is
created, its links attached, and only then started, because cEOS counts its ports at boot. RAM limit 1536 MB is a guess.
cEOS on an Open vSwitch segment is not supported.
