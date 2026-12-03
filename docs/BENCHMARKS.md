# Performance benchmark report – GlycoSlide Viewer 0.2.0

**Scope.** These figures were measured on **synthetic** pyramidal slides (procedurally
generated TMA-like images, JPEG-compressed tiled TIFF read through OpenSlide) on a
**2-vCPU Linux cloud container** with headless Qt and no GPU. They are real
measurements, not estimates. They do **not** describe a Windows laboratory PC, and they
do not cover real scanner files (MRXS, SVS, NDPI…), which were unavailable during
development. Re-run `python scripts/benchmark.py <your slides> --out report.md` on the
target computers with representative slides.

How to read the table:
* "Open" is the time to read the header. "Overview" is the time to build the thumbnail
  shown immediately on screen.
* "Cold tile read" is a single 258×258 read with an empty cache.
* "Jump" means recentring on a random region at native resolution (some jumps also
  rotate) and waiting until every visible tile is loaded, with the cache emptied by
  moving to new regions.
* "Viewport paint" is the time to redraw a full 1920×1080 frame from cached tiles.
* "Continuous pan" is the time per frame while tiles stream in.
* "weak-stain adjustments" / "split comparison" rows include the off-screen frame and the
  adjustment pipeline (LUT + saturation, about 15 ms per full-HD frame on this 2-vCPU machine).
* Memory is the RSS of the whole benchmark process (both slides, exports included).

Date: 2026-12-03 09:47  
Machine: Intel(R) Xeon(R) Processor @ 2.30GHz, 2 logical CPUs, Linux 6.18.44-fc-v1157  
Python 3.13.18, Qt 6.12.1, OpenSlide 4.0.1; viewport 1920×1080, CPU (raster) rendering, 4 tile threads, 768 MB tile cache.

## synthetic_20000x15000_jpeg.tif

Tiled TIFF via OpenSlide, 20,000 × 15,000 px (0.30 gigapixel), 3 levels, 57 MB on disk

| Metric | Result |
|---|---|
| Open (header) | 2 ms |
| Overview thumbnail | 70 ms |
| Fit view fully loaded | 827 ms |
| Cold tile read, level 0 (median / p95) | 2.3 / 3.2 ms |
| Cold tile read, level 1 (median / p95) | 2.0 / 2.3 ms |
| Cold tile read, level 2 (median / p95) | 4.9 / 5.8 ms |
| Jump to new region at native res., all tiles loaded (median / max) | 215 / 258 ms |
| Viewport paint, warm cache, native 0° | 7.0 ms |
| Viewport paint, warm cache, native 33° | 23.1 ms |
| Viewport paint, warm cache, 0.37× 33° | 38.9 ms |
| Viewport paint, warm cache, fit 12° | 10.1 ms |
| Viewport paint, warm cache, native 0°, weak-stain adjustments | 21.2 ms |
| Viewport paint, warm cache, native 33°, weak-stain adjustments | 39.2 ms |
| Viewport paint, warm cache, native 0°, split comparison | 17.8 ms |
| Continuous pan at native res.: frame time (median / p95) | 6.7 / 8.4 ms |
| Process memory after navigation (RSS) | 499 MB (tile cache 260 MB) |
| Export 7500×7500 native region → BigTIFF (zlib, streamed) | 2.0 s (28.6 MP/s, RSS +0 MB) |
| Export 12 cores at native res. → PNG (1716×1716 px each) | 1.9 s (18.4 MP/s) |
| Native-resolution display identical to source pixels | yes |

## synthetic_60000x45000_jpeg.tif

Tiled TIFF via OpenSlide, 60,000 × 45,000 px (2.70 gigapixel), 4 levels, 496 MB on disk

| Metric | Result |
|---|---|
| Open (header) | 2 ms |
| Overview thumbnail | 309 ms |
| Fit view fully loaded | 650 ms |
| Cold tile read, level 0 (median / p95) | 2.2 / 5.6 ms |
| Cold tile read, level 1 (median / p95) | 1.9 / 3.4 ms |
| Cold tile read, level 2 (median / p95) | 6.1 / 11.9 ms |
| Cold tile read, level 3 (median / p95) | 5.0 / 6.8 ms |
| Jump to new region at native res., all tiles loaded (median / max) | 173 / 241 ms |
| Viewport paint, warm cache, native 0° | 7.3 ms |
| Viewport paint, warm cache, native 33° | 20.1 ms |
| Viewport paint, warm cache, 0.37× 33° | 37.3 ms |
| Viewport paint, warm cache, fit 12° | 17.2 ms |
| Viewport paint, warm cache, native 0°, weak-stain adjustments | 22.0 ms |
| Viewport paint, warm cache, native 33°, weak-stain adjustments | 38.0 ms |
| Viewport paint, warm cache, native 0°, split comparison | 17.6 ms |
| Continuous pan at native res.: frame time (median / p95) | 7.9 / 16.3 ms |
| Process memory after navigation (RSS) | 924 MB (tile cache 318 MB) |
| Export 8192×8192 native region → BigTIFF (zlib, streamed) | 2.3 s (29.1 MP/s, RSS +0 MB) |
| Export 12 cores at native res. → PNG (5144×5143 px each) | 18.2 s (17.4 MP/s) |
| Native-resolution display identical to source pixels | yes |


## Rendering accuracy (automated tests, `tests/test_gui.py`)

| Check | Result |
|---|---|
| Native resolution (1 slide px = 1 device px), 0°: displayed pixels vs. source pixels | identical (bit-exact) |
| 90° rotation at native resolution vs. `numpy.rot90` of the source | identical (bit-exact) |
| Free rotation (33.3°, −71.9°) at 0.2×, 0.7×, 1.0×, 2.3×: tiled rendering vs. one untiled draw | < 0.05 % of pixels differ by more than 3 grey levels; no seams or gaps (the same test fails with the seam fix removed) |
| Level selection never stretches a coarser level when a finer one is needed | passed for scales 0.05–0.9 |
| Exported core (native, original orientation) vs. source pixels inside the mask | identical; transparent outside |
| Streamed BigTIFF region export vs. source | identical |
| Slide rotation changes stored grid or core coordinates | no (checked after rotate, save and reopen) |
| Adjusted display at native resolution vs. the adjustment applied to the source pixels | identical (bit-exact) |
| "Original" comparison mode and disabled adjustments vs. source pixels | identical (bit-exact) |
| Split view: left half = source, right half = adjusted source | identical (bit-exact) |
| Workspace background outside the slide after adjustments | unchanged |
| Source file / tiles after adjustments | unchanged; core and region exports stay original unless "adjusted colours" is chosen |

The automated suite (81 tests) passes in about 11 s on the same machine.
