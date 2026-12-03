# Changelog

## 0.2.1 – 2026-12-03 – Standalone Windows distribution

### Added
* GitHub Actions workflow (`.github/workflows/build-windows.yml`). It runs the tests on
  Windows, builds the `.exe`, **self-tests the frozen `.exe`**, and produces an installer
  and a portable zip. Tags publish a GitHub Release.
* Built-in installation check `--self-test` (readers, pixel accuracy, rendering, export,
  project), with `--report FILE`. Works in the windowed `.exe`, where results appear in a
  dialog when no console is attached.
* Application icon (window, `.exe`, installer) and Windows version information for the
  `.exe`.
* Installer: per-user install, Start-menu self-test shortcut, optional desktop shortcut
  and `.gsproj` file association, Windows 10+ x64 check, version passed in from the build.
* `build_windows_exe.bat` now also self-tests the build and creates the portable zip.
* `docs/DISTRIBUTION.md` (for users and for whoever builds the program).

## 0.2.0 – 2026-12-03 – Non-destructive image adjustments

### Added
* Display adjustments per slide: brightness, contrast, gamma, exposure, saturation and
  red/green/blue colour balance. They run as a cached lookup table plus an OpenCV
  saturation blend, act only on the displayed frame inside the slide outline, and never
  touch the source, tile cache, coordinates or overlays.
* Presets: Weak stain, Weak stain (strong), Pale/faded H&E, High contrast, Greyscale.
  The weak-stain presets lower exposure first so the near-white background is not
  clipped; tests check that pale-stain contrast increases by 1.6× or more.
* Comparison of original and adjusted: split view with a draggable divider (F8),
  show-original (F9), on/off bypass (Ctrl+Alt+A), reset (Ctrl+Alt+R). On-screen labels
  and a status-bar indicator show which view is displayed.
* "Image Adjustments" panel (sliders, number fields, a reset for each control, presets,
  apply to all open slides) and an "Image" menu.
* Optional "adjusted colours" in core and region exports (off by default), with the
  parameters written to the export metadata.
* Adjustments are saved in and restored from projects.
* 11 new tests (81 in total); the benchmark now measures paint time with adjustments and
  split view.

### Fixed during development
* The first weak-stain preset clipped the near-white background and pale stain to pure
  white (found by a test). It was retuned to lower exposure before raising contrast.
* Adjustments were first applied to the dark workspace background outside the slide.
  They are now clipped to the slide outline, and a test covers this.

## 0.1.0 – 2026-12-03 – Phase 1: core viewer and mandatory TMA features

### Added
* Modular architecture (`io`, `render`, `tma`, `export`, `project`, `ui`, `core`).
* Slide readers: OpenSlide (MRXS, SVS, NDPI, SCN, VMS/VMU, BIF, vendor and generic TIFF),
  tifffile/zarr (TIFF, BigTIFF, pyramidal and OME-TIFF; virtual levels for single-level
  images), Pillow (PNG, JPEG, BMP). Thread-safe region reads, calibration and objective
  power from metadata, ICC profile support.
* MRXS companion-directory validation with specific diagnostic messages.
* Tile-based renderer:
  * level selection aware of high-DPI screens;
  * asynchronous loading by priority and cancellation of tiles no longer needed;
  * prefetching in the panning direction and of the next coarser level;
  * size-limited LRU cache;
  * coarse tiles and the overview fill the view while loading;
  * seam-free drawing (1-px borders and per-cell clipping);
  * optional OpenGL viewport;
  * interpolation can be switched off.
* Navigation:
  * zoom at the cursor and panning;
  * fit, 1:1, magnification presets with a digital-zoom indication;
  * full screen, history, bookmarks, overview navigator.
* Arbitrary-angle rotation and flipping: 90° and 180° buttons, slider, typed angle,
  steps of 0.1°, 0.5°, 1° and 5°, dragging with the mouse, Alt+wheel. The angle appears
  in the toolbar and status bar and is saved in projects.
* TMA Grid Manager:
  * creation methods A–D;
  * multiple independent grids;
  * handles for corners, edges, rotation, position and line ends/whole lines;
  * line insertion and deletion; numeric settings; lock and visibility;
  * duplicate and delete; undo and redo.
* Core correction: move, resize, change shape, polygon redraw, split, merge, exclude
  fragments, add missing core, status (missing, damaged, folded, insufficient),
  exclusion, review state. Expected cell, tissue boundary and analysis suitability are
  kept separate.
* Naming conventions (templates, letter or number labels, origin, padding). CSV and
  Excel import of identifiers and patient data. Editable core table and tree linked to
  the slide; review mode with shortcuts; display settings and modes.
* Exports from source pixels:
  * cores (PNG/TIFF/JPEG; native or downsampled; core, cell or bounding-box crops with
    transparency; scale bar and label; original, displayed or grid-aligned orientation;
    file-name templates; JSON and CSV metadata);
  * regions (streamed TIFF/BigTIFF, PNG, JPEG, with metadata).
* Projects (`.gsproj`): atomic saves, relative-path fallback, recovery autosave and
  restore. Grid JSON/CSV and core-table CSV/Excel export; grid JSON import.
* Light and dark themes; status bar with magnification, cursor position (px/µm), µm/px,
  pyramid level, dimensions, rotation, tile state and memory.
* Logging, crash trace, error dialog for unexpected errors, dependency diagnostics
  (`--diagnose`).
* 70 automated tests, synthetic slide generator, benchmark script.
* Windows install, run, build and test scripts; PyInstaller spec; Inno Setup script.

### Fixed during development
* Visible tile seams under smooth interpolation at magnifications above 1× (found by the
  seam test). Fixed by clipping tiles to their cells.
* The PyInstaller build missed the versioned OpenSlide library (`libopenslide.so.1`) and
  failed on the `pkg_resources` runtime hook. The spec now adds the library explicitly
  and excludes `pkg_resources`.
