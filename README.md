# GlycoSlide Viewer 0.2.1

A desktop application for viewing whole-slide microscopy images and managing tissue
microarray (TMA) grids. It works fully offline, with no accounts, cloud services or
telemetry.

> **For research use only.** GlycoSlide Viewer is not a medical device. It has not been
> validated for diagnosis and must not be used for clinical decisions.

This release covers **Phase 1 (the core viewer)**, all **11 mandatory first-release
features** in section 26 of the specification, and **non-destructive image adjustments**
with a weak-stain preset and original-versus-adjusted comparison (new in 0.2.0). The [Known limitations](docs/KNOWN_LIMITATIONS.md)
document lists what has not been done yet and what has not been tested.

## Quick start (Windows)

**Users (no Python needed):** run `GlycoSlideViewer-Setup-<version>.exe` (per-user, no
administrator rights), or unzip `GlycoSlideViewer-<version>-portable-win64.zip` and start
`GlycoSlideViewer.exe`. To check that an installation works, run
`GlycoSlideViewer.exe --self-test` (also available in the Start menu).

**Building those two files:** see [docs/DISTRIBUTION.md](docs/DISTRIBUTION.md). Either
push this folder to GitHub, where `.github/workflows/build-windows.yml` builds, tests and
packages the program on a Windows machine automatically, or run `build_windows_exe.bat`
once on any Windows PC that has Python.

**Developers:** `install_windows.bat` creates a `.venv` and `run_windows.bat` starts the
viewer from source. On Linux or macOS use `./run.sh`. `python -m glycoslide --diagnose`
lists the dependencies and `--self-test` runs the installation check.

## What Phase 1 does

* **Opening slides.** MRXS is opened through OpenSlide. Before opening, the app checks the
  companion directory: `Slidedat.ini`, the index file, every `Data*.dat` file and the tile
  compression. If something is wrong, the error message names the cause: a missing folder,
  missing files, corrupted metadata, unsupported compression or a missing library. The app
  also reads SVS, NDPI, SCN, VMS/VMU and BIF through OpenSlide; TIFF, BigTIFF, pyramidal
  TIFF and OME-TIFF through tifffile/zarr; and PNG, JPEG and BMP through Pillow.
* **Tile-based rendering.** Only the tiles in view are read. The app picks the pyramid
  level automatically and never stretches a coarser level when a finer one exists. Tiles
  load in the background, nearest the centre first. Tiles that are no longer needed are
  dropped from the queue, and tiles in the panning direction are fetched in advance. The
  tile cache has a configurable size limit (least recently used tiles are removed first).
  While tiles load, coarser tiles and a whole-slide overview fill the view, so it never
  shows holes. Tiles share 1-pixel borders and are clipped to their cells, so there are
  no visible seams. This is checked automatically against a single untiled drawing.
* **Accurate display.** At native resolution, the displayed pixels are identical to the
  source pixels (verified in tests). The app supports high-DPI screens, including true
  1:1 display. Interpolation can be turned off for pixel-level inspection. Embedded ICC
  colour profiles are applied (this can be switched off). Areas without scanned data are
  shown in a neutral colour.
* **Navigation.** Zoom with the mouse wheel around the cursor; pan by dragging; zoom
  smoothly at any level. Fit-to-window, actual pixels (1:1), full screen and back/forward
  history are available, as are magnification presets from 1× to 100×. The app shows when
  the zoom goes beyond the scanner's resolution (digital zoom). An overview map shows the
  rotated viewport. Bookmarks are supported.
* **Rotation.** The slide can be rotated to any angle from −180° to +180°. Controls: 90°
  and 180° buttons, a slider, typed values, steps of 0.1°, 0.5°, 1° and 5°, dragging with
  the mouse, Alt+wheel, and reset. The image can be flipped. Rotation is purely a change
  of coordinates. The view keeps its centre and magnification when rotated. The angle
  appears in the toolbar and status bar and is saved in the project.
* **TMA Grid Manager.** Grids can be created in four ways:
  * **A:** drag a rectangle and enter the number of rows and columns;
  * **B:** click four corners (skewed arrays are supported);
  * **C:** draw the row and column lines yourself (uneven and tilted lines are allowed;
    lines can be added or deleted later, and each line end can be moved);
  * **D:** place individual circular, elliptical, rectangular or polygonal cores.

  A slide can hold several independent grids. Each has its own name, colour, rows and
  columns, core diameter, spacing and rotation, and can be locked or hidden. Grids can be
  moved, rotated, resized, duplicated and deleted, with undo and redo. Handles let you
  adjust corners, edges, rotation, position and individual lines. Numeric fields and the
  arrow keys also work.
* **Core correction.** You can move a single core, resize it, change its shape, or redraw
  it as a polygon. You can split or merge cores, exclude fragments, add a core to an empty
  cell, and mark a core as missing, damaged, folded or insufficient, or exclude it from
  analysis. The app keeps three things separate: the **expected cell**, the **actual
  tissue boundary**, and whether the core is **suitable for analysis** (status OK, not
  excluded and approved in review).
* **Identifiers and review.** Core identifiers follow naming templates such as `A1`,
  `TMA1_A1` and `Patient001_Core1`. You can choose letters or numbers, the numbering
  origin and zero padding. Identifiers and patient data can be imported from CSV or Excel.
  The panel includes a tree view, an editable table linked to the slide in both
  directions, and a **review mode** with keyboard shortcuts.
* **Exports.** Cores and regions are read **from the source image**, never captured from
  the screen. You can export:
  * one core, a selection, a whole grid, all approved cores, or all cores;
  * as PNG, TIFF or JPEG, at native resolution or a lower one;
  * as a core, polygon, cell or bounding-box crop, with a transparent background where
    the format allows;
  * with an optional scale bar and identifier burned in;
  * in the original orientation or rotation-corrected (the interpolation method is
    recorded).

  Regions can be exported from the viewport or a drawn rectangle. TIFF and BigTIFF
  exports are streamed tile by tile, so very large regions do not need much memory. Every
  export writes JSON metadata (source, coordinates, calibration, resampling, burn-ins);
  core exports also write a CSV file.
* **Image adjustments (0.2.0).** Brightness, contrast, gamma, exposure, saturation and
  red/green/blue colour balance can be set per slide, with sliders, number fields, a
  reset button for each control, and an on/off bypass. Presets are available: **Weak
  stain**, Weak stain (strong), Pale/faded H&E, High contrast and Greyscale. To compare the
  original and adjusted images, use the **split view** with a draggable divider (F8) or
  **show original** (F9). Adjustments change only the displayed frame, inside the slide
  outline. The source file, tile cache, coordinates, calibration and overlays are never
  changed. Exports use the original colours unless "adjusted colours" is chosen; the
  settings are then written into the export metadata. Adjustments are saved in the
  project.
* **Projects.** Projects are saved as `.gsproj` (JSON). A project stores references to the
  slides, never copies of the image data. It also stores the view and rotation, grids,
  core corrections and metadata, bookmarks, manual calibration, display settings and
  export preferences. Saving is atomic. A recovery copy is autosaved, and the app offers to
  restore it after a crash. Grids can be exported to JSON or CSV and imported from JSON;
  core tables can be exported to CSV or Excel.

## Architecture

```
glycoslide/
  app.py               entry point, high-DPI setup, logging, crash handler, --diagnose
  core/                geometry (view transform), settings, logging, diagnostics
  io/                  SlideReader interface; OpenSlide, tifffile/zarr and Pillow backends;
                       MRXS validation; format detection (factory)
  render/              LRU tile cache, asynchronous prioritised tile loader, viewer widget,
                       overlays (TMA, scale bar), display adjustments (adjust.py)
  tma/                 grid/core model, naming conventions, table and grid import/export
  export/              core and region export (source pixels, metadata)
  project/             slide document (state and undo), project files and recovery
  ui/                  main window, TMA panel, adjustments panel, navigator, tools, dialogs, themes
tests/                 pytest suite (82 tests) and a synthetic slide generator
scripts/benchmark.py   benchmark for any slide (run it on real slides)
packaging/             PyInstaller spec, Inno Setup script, icon
.github/workflows/      automatic Windows build (exe, installer, portable zip)
docs/                  user manual, benchmark report, known limitations
```

All stored coordinates use the slide's full-resolution (level 0) pixel grid. Every
on-screen position is computed from them with one forward/inverse transform (zoom,
rotation, flips). TMA grids add their own (u, v) coordinates on top. Future modules can
reuse the `SlideReader`, `TMAState` and exporter interfaces without changing the viewer.
These include automatic core detection, segmentation, IHC quantification and batch
processing.

## Testing

Run `python -m pytest` (headless with `QT_QPA_PLATFORM=offscreen`). The suite covers:

* coordinate round-trips for every rotation and flip;
* exact source pixels for each reader, and concurrent reads from several threads;
* MRXS checks on deliberately broken companion directories;
* corrupt files raising clean errors;
* display identical to the source at native resolution and at 90°;
* no tile seams at free angles (compared with a single untiled draw);
* tile request cancellation;
* mouse editing under rotation, with undo and redo;
* every grid creation method and the split and insert-line tools;
* core export with exact pixels and transparent masks;
* streamed BigTIFF region export;
* project save and reopen, and CSV/Excel import and export;
* adjustment maths, the weak-stain preset (stain contrast against the background roughly
  doubles without clipping the background), a bit-exact adjusted, original and split
  display, an unchanged workspace background, and adjusted versus original exports;
* a full main-window workflow.

## Licensing of components

The program uses OpenSlide (LGPL-2.1), Qt/PySide6 (LGPL-3.0), tifffile (BSD-3), zarr
(MIT), imagecodecs (BSD-3), NumPy (BSD-3), Pillow (MIT-CMU), OpenCV (Apache-2.0),
openpyxl (MIT) and psutil (BSD-3). These libraries are loaded dynamically and are not
modified. The PyInstaller build keeps them as separate replaceable files, as the LGPL
requires. Choose a licence for GlycoSlide Viewer itself before distributing it.
