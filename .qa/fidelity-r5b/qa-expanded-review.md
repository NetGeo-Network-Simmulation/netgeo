# R5b expanded visual QA — 2026-10-16

- All renders are 1600 px and were produced through `tools/blender/run_blender.py` only. The first ONU batch used 48 samples; the blocker fixes and remaining matrix used 16 samples.
- The expanded matrix now covers all 20 R5b assets. Solid, Benetel, Airspan, Mavenir, Comba, EnGenius, Araknis, Hikvision, Peplink, and Tenda now have front plus three-quarter evidence.
- The bounded ONU detail pass is complete: Skyworth has four folded antennas and its LED face; Hitron has its full rear connector/power field; Actiontec includes MoCA/DC/reset; GLCOM includes dual USB/DC; Comtrend now has its black vented identity and LED face; Vantiva has a clean front/rear split.
- Rear three-quarter renders verify the new connector fields for Skyworth, Hitron, Actiontec, GLCOM, Comtrend, and Vantiva.
- Compared with `.qa/fidelity-ccr2116-34.png`, the corrected ONU/ONT set now has readable product character and connector inventory while retaining four draw calls and the verified loader envelopes.
- Final polish is complete: Humax now has a clean front status treatment plus a rear USB/DC/reset and subscriber connector field.
- Benetel, Airspan, Mavenir, and Comba now include differentiated rear service connectors and mounting hardware; Airspan uses a strand clamp instead of the generic pole frame.
- Targeted 1600 px front/rear-three-quarter renders confirm the five final-polish assets without clipping. No additional R5b render or service-face follow-up remains.
- The R5a polish matrix now also has 1600 px front/three-quarter evidence for Adtran FSP 3000, Ceragon IP-50GP, Ekinops C200HC, Fujitsu 1FINITY T310, Padtec Combiner, Smartoptics DCP-M8, Tarana G2 and RADWIN JET DUO. Rear-three-quarter evidence covers the Tarana, RADWIN and Mimosa pole hardware.
- R5b ships 20 newly supported assets. Askey RTF6105VW and Parallel Wireless CrossFire X2RU remain intentionally unmodelled because their pack records explicitly lack verified chassis dimensions; inventing an envelope would violate the exact-envelope gate.
