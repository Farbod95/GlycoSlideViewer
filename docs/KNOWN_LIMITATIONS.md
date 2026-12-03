# Known limitations (version 0.2.1)

This document separates what has been **implemented and tested**, what is **implemented
but not yet tested**, and what has **not been implemented yet**.

## 1. Testing status of file formats

| Format | Backend | Status |
|---|---|---|
| Tiled pyramidal TIFF / BigTIFF | OpenSlide (generic-tiff) | **Tested** on synthetic slides up to 2.7 gigapixels (zlib and JPEG); pixel-exact |
| Pyramidal OME-TIFF (SubIFDs), BigTIFF | tifffile + zarr | **Tested** on synthetic slides (RGB); pixel-exact; calibration read from OME-XML |
| Single-level (striped) TIFF | tifffile + virtual levels | **Tested** |
| PNG, JPEG, BMP | Pillow (in-memory pyramid) | **Tested** (≤ 400 megapixels) |
| Embedded ICC profiles | Pillow ImageCms | Code path **tested** with an sRGB profile; vendor profiles not tested |
| **MRXS** (3DHISTECH) | OpenSlide 4.0.1 | Companion-directory validation **tested** on constructed directories (missing folder, missing Slidedat.ini, missing data files, unsupported compression, corrupt data, case-insensitive names). **Not yet tested on a real MRXS scan** (none was available in the build environment, which had no internet access to the OpenSlide test data). |
| SVS, NDPI, SCN, VMS/VMU, BIF | OpenSlide 4.0.1 | Implemented through OpenSlide's reference readers, but **not yet tested** with real files |

Before relying on the application, open representative MRXS slides (and any other
vendor formats you use). Run `python scripts/benchmark.py your_slide.mrxs` and the
manual checks in section 6.

Multichannel fluorescence OME-TIFF (more than 4 channels) is shown as greyscale of the
first channel; channel selection and pseudo-colour are not implemented. Images with 16-bit
or float samples are scaled to 8 bits for display only (99.9th-percentile scaling per tile).

## 2. Platform and packaging

* The application was developed and tested on **Linux** (Python 3.13, PySide6 6.12)
  using headless Qt.
* **Windows `.exe`, installer and GitHub workflow have not been run on Windows yet**,
  because this was developed in a Linux environment. What was verified:
  * the same PyInstaller spec builds on Linux, and the frozen program passes `--self-test`
    (OpenSlide and tifffile readers, pixel-exact rendering, export, project);
  * the workflow passes `actionlint`.

  The first GitHub run (or `build_windows_exe.bat`) is therefore the first Windows build.
  It stops if the tests or the `.exe` self-test fail, so a broken build is not packaged.
* The `.exe` is not code-signed, so Windows SmartScreen shows a warning on first start
  (see DISTRIBUTION.md).
* GPU (OpenGL) compositing can be switched on (Preferences / Slide & View) but is **off by
  default and untested**: the build environment had no OpenGL. The CPU renderer is the
  tested default.
* No screen-reader or keyboard-only accessibility review has been done.

## 3. Rendering

* With **rotated views at intermediate zoom**, a viewport paint takes about 20–40 ms on
  a 2-core Xeon (see `BENCHMARKS.md`). Unrotated navigation is faster (5–8 ms).
  Pyramids with a downsample step of 4 (typical of SVS) are the worst case. If this is
  too slow on lab computers, OpenGL compositing is the planned improvement.
* Very large **single-level** TIFFs (no pyramid) work, but the first view at low zoom
  must decode the whole image (virtual levels down to ÷32). Convert them to pyramidal
  TIFF for routine use.
* With **image adjustments** active, each repaint also renders an off-screen frame and
  applies the adjustment pipeline. This adds about 15 ms per full-HD frame on the 2-vCPU
  test machine (21–39 ms in total). On 4K screens the cost roughly quadruples. Switching
  adjustments off removes the cost entirely (the original rendering path is used).
* Adjustments act on the screen frame, after interpolation. At magnifications below 1×,
  adjusting before or after averaging gives slightly different results. Adjusted exports
  apply them after downsampling, and the metadata records this.
* The **weak-stain presets** were tuned on synthetic pale-stain and background colours
  only (tests/test_adjust.py). Check them visually on your own weak-DAB or lectin
  slides and adjust them; save your own values in a project.
* The overview panel shows the slide unrotated, with the rotated viewport outline.
* View rotation is not part of undo/redo; use navigation history (Alt+←/→) instead.

## 4. TMA tools

* **Method C (drawn lines):** under strong keystone distortion, inner lines are fitted in
  the grid's bilinear (u, v) space. The fit is exact for rectangles and parallelograms
  and an approximation otherwise.
* Dragging an **edge handle** is an affine stretch about the opposite edge. Use the
  corner handles for non-rigid (keystone) corrections.
* **Merge** creates the convex hull of the selected regions. Concave unions are not
  supported; redraw the polygon if necessary.
* After an anisotropic stretch, a user-corrected **elliptical** core keeps its radii and
  only its centre moves. Polygon cores are transformed exactly.
* **Tissue area** is not measured: the table reports only the *boundary area*. Automatic
  tissue segmentation is planned for a later release.
* Automatic core detection (§21.9) is **not implemented** in this release (allowed by
  §26). Manual creation works on its own.
* TMA grids have not been tested on real TMA slides (regular, rotated, multiple arrays,
  missing or displaced cores, weak or strong staining, folds; §25). The synthetic tests
  cover rotated grids, missing cores and displaced (corrected) cores. Validation on real
  slides is still required.

## 5. Not yet implemented (later phases)

| Feature (spec section) | Planned phase |
|---|---|
| Remaining §7 items: automatic white balance from a background region, sharpness, colour inversion, RGB/intensity histograms. *Brightness, contrast, gamma, exposure, saturation, RGB balance, greyscale, presets and original/adjusted comparison were added in 0.2.0.* | 2 |
| Side-by-side 2/4-panel comparison with synchronised zoom/navigation and landmark alignment (§11). *Tabs for several slides are available.* | 2 |
| Colour deconvolution (H&E, H-DAB, H-Permanent Red, custom vectors) (§8) | 3 |
| General annotations (rectangle/ellipse/polygon/freehand/point/line/text, grouping, GeoJSON) (§9) | 3 |
| Measurement tools (distance, area, perimeter, angle) (§10). *Calibrated scale bars, cursor µm coordinates and core/region dimensions are available.* | 3 |
| TMA montage generation (§23) | 2–3 |
| Export of individual stain channels and of "adjusted" colours (§12, §22). *Every export is currently unadjusted, apart from the optional ICC conversion, and this is recorded.* | 2–3 |
| Automatic core detection, segmentation, IHC quantification, H-score, batch processing, LocalTMA integration (§16, §21.9) | later |

## 6. Recommended manual checks before scientific use

1. Open a real MRXS slide with its folder; confirm that the overview, all magnifications
   and the colours match the scanner's own viewer (CaseViewer).
2. Rename or remove one `Data*.dat` file in a copy and confirm that the error message
   names it.
3. Compare the cursor µm coordinates and a scale bar with a known structure or a stage
   micrometer.
4. Build a grid on a real TMA, rotate the slide, save, close, reopen and export. Then
   confirm that the exported cores match the regions you selected (the metadata JSON
   lists the source coordinates).
5. Run `scripts/benchmark.py` on your typical slides on a typical lab computer and keep
   the report.
