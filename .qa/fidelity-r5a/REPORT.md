# Fidelity R5a visual QA

All 17 chassis were built and rendered through `tools/blender/run_blender.py`. Each chassis has `front` and `34` Eevee PNGs in this directory. Representative white-box, optical, outdoor PtP, and AP renders were visually inspected. Asset statistics are also retained in `chassis-stats.json` and `asset-stats.json`.

| Asset | Size (KiB) | Triangles | BBox W x D x H (mm) |
|---|---:|---:|---:|
| as7726-32x.glb | 99.0 | 2,771 | 482.42 x 515.14 x 43.46 |
| aurora-615.glb | 107.9 | 3,768 | 482.67 x 469.97 x 43.95 |
| aurora-830.glb | 106.4 | 2,947 | 482.42 x 649.90 x 43.95 |
| s9600-72xc.glb | 121.6 | 4,641 | 482.42 x 609.38 x 87.89 |
| sn5600.glb | 134.9 | 4,584 | 482.42 x 720.21 x 87.89 |
| 6500-d14-s14.glb | 106.9 | 800 | 482.42 x 279.91 x 577.15 |
| dcp-m-mux.glb | 86.6 | 1,365 | 482.42 x 509.77 x 44.43 |
| combiner-10g-odu-xc.glb | 57.9 | 1,166 | 482.67 x 242.43 x 44.43 |
| ekinops360-c200hc.glb | 70.1 | 1,033 | 482.67 x 269.04 x 86.91 |
| 1finity-t310.glb | 75.3 | 1,505 | 482.91 x 449.95 x 44.43 |
| fsp3000-cloudconnect-sh1r.glb | 79.5 | 978 | 482.42 x 540.04 x 44.43 |
| sdx-6320.glb | 63.5 | 1,732 | 482.67 x 225.10 x 65.92 |
| ip-50gp.glb | 56.9 | 1,141 | 482.67 x 250.00 x 43.95 |
| jet-duo-5ghz.glb | 52.7 | 270 | 300.05 x 160.10 x 500.00 |
| g2-base-node.glb | 42.7 | 430 | 622.07 x 153.32 x 481.93 |
| b6x-backhaul.glb | 47.2 | 325 | 230.71 x 89.05 x 290.04 |
| xv3-8.glb | 44.0 | 495 | 235.35 x 235.35 x 41.99 |

Rack assets include their 19-inch ears in measured width. Outdoor dimensions include the authored neutral mounting bracket and remain within the pack envelope. The largest chassis is 134.9 KiB, below the 1.5 MiB budget; all 18 generated FRUs are below 7 KiB.
