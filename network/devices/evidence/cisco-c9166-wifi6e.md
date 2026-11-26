# Cisco Catalyst 9166 Wi-Fi 6E (wireless-ap:cisco-c9166-wifi6e)

GLB `frontend/public/3d/brands/cisco/c9166.glb`, builder `_rollout('c9166')`, spec `fidelity_spec.c9166`.
Status key: V = vendor-primary source read; UNVERIFIED = authored visual cue. `fidelity: verified`.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x L x H | 241.3 x 241.3 x 56.9 mm | V | https://www.cisco.com/c/en/us/products/collateral/wireless/catalyst-9166-series-access-points/catalyst-9166-series-access-points-ds.html | n/a |
| Form / software side | Ceiling-mount 0 RU AP; IOS XE access-point image (`ios-ap`) | V | same | n/a |
| Cooling / power | Fanless; PoE or optional 54 V DC | V | same | connector offsets measured where labelled |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-3 | radio-2g4, radio-5g, radio-6g | Integrated radios | no physical connector claimed | virtual `top` anchors at the top-face centre | type V; positions are virtual by definition | n/a |
| 4 | eth0 | 100M/1G/2.5G/5G RJ-45 with PoE-in | generic 8P8C opening; 5GBASE-T maximum V | underside/front plane x=-9.4, z=-7.0 | count/type V; position measured | derived-from-official-image: hardware guide 357831.jpg, 857 x 600 px; scale_factor=0.2936 mm/px (241.3 mm / 822 px) |

The second RJ-45 in the measured connector recess is the console. It is not a pack data interface and has no `port_` hook, matching the pack provenance.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | PoE 802.3bt/UPoE, 802.3at or 802.3af staging; optional DC input | V | DC jack position measured, PoE budget V |
| Fans | None (fanless) | V | n/a |
| Slots | None in the pack; mounting bracket is an accessory, not a device slot | V | n/a |

## Hooks
`port_001..004`; `led_p004_link/act` for the physical RJ-45. The radio anchors are marked virtual and the model makes no LED claim for them.

## Open items
- The pack radio speeds are retained as supplied; this 3D run does not reinterpret them as connector geometry.
- The optional mounting bracket is not baked into the chassis envelope.

## Official accessories
Cisco illustrates the `AIR-AP-Bracket-2` ceiling bracket and `CW-MNT-ART2-00` articulating arm. These are mounting accessories, not a 19-inch rack kit; no accessory mesh is included.

## Measurement (official images, 26 Nov 2026)
The underside hardware figure was downloaded to `.v14-data/datasheets/batch4/c9166/panel-357831.jpg` (ignored). The main 5GbE RJ-45, console, DC jack and reset pinhole are visible in one recess; the model uses the measured 5GbE centre and the shared console cue. Tolerance about +/-0.7 mm x and +/-1.5 mm z.
