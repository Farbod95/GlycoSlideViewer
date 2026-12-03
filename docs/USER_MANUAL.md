# GlycoSlide Viewer – User Manual (version 0.2.0)

*For research use only – not validated for diagnosis.*

## 1. Opening slides

Open slides with **File ▸ Open slide (Ctrl+O)**, by dragging files onto the window, or by
passing them on the command line. Several slides can be open at once; each one gets a
tab and appears under **Slides & Bookmarks** on the left.

**MRXS (3DHISTECH):** keep `Name.mrxs` next to its folder `Name\`, which holds
`Slidedat.ini`, `Index.dat` and the `Data*.dat` files. Always copy both together. If the
slide cannot be opened, the message explains why: a missing folder or data files,
corrupted `Slidedat.ini`, unsupported tile compression, or a missing OpenSlide library.

The original files are only ever read. They are never modified.

## 2. Navigation

| Action | How |
|---|---|
| Zoom at the cursor | Mouse wheel (sensitivity in Edit ▸ Preferences) |
| Pan | Left-drag on empty tissue, middle-drag anywhere, or the arrow keys |
| Fit to window / Actual pixels (1:1) | Ctrl+0 / Ctrl+1 |
| Zoom in / out | Ctrl++ / Ctrl+− |
| Magnification presets 1×–100× | Toolbar combo box or View ▸ Magnification |
| Navigation history | Alt+← / Alt+→ |
| Full-screen viewer | F11 |
| Overview | Click or drag in the **Overview** panel; the red outline is the current viewport |
| Bookmarks | Ctrl+B to add; double-click to return |

**Magnification:** the status bar shows the display magnification relative to the
scanner's objective, taken from slide metadata or estimated from µm/px (marked as
estimated). When **(digital)** appears, you have zoomed past the scanned resolution:
pixels are only enlarged and **no extra optical detail is created**. The **Slide & View**
panel explains this in words. **Smooth interpolation** (Ctrl+I) can be switched off to
see individual pixels when magnified.

The status bar also shows the cursor position (pixels, and µm if calibrated), µm/px with
its source, the current pyramid level, image size, rotation, tile loading and cache
state, and memory use.

## 3. Rotation and flipping

* Ctrl+← / Ctrl+→ rotate by 90°, Ctrl+↓ by 180°, and Ctrl+↑ resets the rotation.
* The toolbar angle box, the **Slide & View ▸ Rotation** slider and the number field
  accept any angle from −180° to +180° in 0.1° steps.
* Buttons rotate by ±0.1°, ±0.5°, ±1° and ±5°. Alt+wheel rotates by 1° (add Shift for 0.1°).
* The **Rotate (drag)** tool rotates the slide as you drag around the viewport centre
  (hold Shift for whole degrees).
* View ▸ Flip horizontally / vertically.

Rotation changes only how the slide is displayed. The magnification and the slide point
at the centre stay the same. Grids, cores and measurements are stored in the original
slide coordinates, so they stay attached to the tissue at any angle. The angle is saved
in the project.

## 4. Spatial calibration

The µm/px value is read from the scanner metadata. If there is none, measurements are
shown in **pixels** and scale bars are hidden. You can enter a calibration with
**Tools ▸ Spatial calibration**. A manual calibration is labelled "manual" everywhere,
including exports.

## 4a. Image adjustments (display only)

Open **Image ▸ Image adjustments (Ctrl+Shift+A)** or the **Image Adjustments** panel.
Each slide has its own settings.

| Control | Effect | Neutral |
|---|---|---|
| Brightness | adds an offset (−0.5 to +0.5 of full scale) | 0 |
| Contrast | stretches values around mid-grey | 1 |
| Gamma | mid-tones: below 1 darker, above 1 brighter | 1 |
| Exposure (EV) | multiplies intensity by 2^EV (−1 EV halves it) | 0 |
| Saturation | 0 = greyscale, above 1 = stronger colours | 1 |
| Red / Green / Blue balance | per-channel gain (colour balance) | 1 |

These are applied in a fixed order: colour balance and exposure, then contrast and
brightness, then gamma, then saturation.

* Drag a slider or type a value. **↺** resets one control and **Reset all**
  (Ctrl+Alt+R) resets them all. **Adjustments on** (Ctrl+Alt+A) switches them off
  temporarily without losing them.
* **Presets** (panel or Image menu):
  * **Weak stain** – for faint chromogen (weak DAB, weak lectin or glycan staining) on a
    light background. It lowers exposure so the near-white range is not clipped, then
    raises contrast, darkens mid-tones and increases saturation. The difference between
    pale stain and background is roughly doubled. Very dark structures, such as strongly
    stained nuclei, lose detail.
  * **Weak stain (strong)** – stronger again; the background becomes light grey.
  * Pale/faded H&E, High contrast, Greyscale.

  A preset can then be fine-tuned with the sliders.
* **Apply to all open slides** copies the current settings to every open tab.
* **Compare original and adjusted:**
  * **Split view** (F8): the original is on the left and the adjusted image on the right.
    Drag the white divider to move it.
  * **Original** (F9): shows the unadjusted pixels.
  * **Adjusted**: the normal adjusted view.

  The status bar shows which view is on screen.

Adjustments change only what is drawn on screen, and only inside the slide outline.
The slide file, tile cache, coordinates, calibration, TMA overlays and scale bar are not
affected. Exports use the **original colours** unless you tick **Use adjusted colours (as
displayed)** in the export dialog. The adjustment values are then saved in the export
metadata. They are applied after downsampling and before any rotation or masking.
Adjusted images are for visual inspection; do not use them for intensity measurements.
The settings are saved in the project.

## 5. TMA grids

### 5.1 Creating a grid ("Create TMA Grid" in the toolbar; the arrow next to it shows all methods)

* **A – Rectangle:** drag a rectangle over the cores, then enter the rows, columns,
  name, core diameter and naming convention. The grid follows the screen orientation, so
  rotate the slide first to align a tilted array.
* **B – Four corners:** click the four outer corners in any order; they are sorted
  automatically. Skewed or keystoned arrays are supported.
* **C – Drawn lines:** drag a line along every row boundary and every column boundary,
  including the outer frame lines, then press Enter or double-click. The outer lines form
  the frame; the inner lines may be unevenly spaced and tilted. Backspace removes the
  last line.
* **D – Individual cores:** **Place core** (the orange circle button; Shift keeps it
  circular) or polygon placement. A core placed inside a grid cell replaces that cell's
  automatic core, keeping its identifier and data, or is added as an extra region.
  Outside any grid it becomes an independent core. Use **Assign to cell…** to link it to
  a grid later.

A slide can hold any number of independent grids, each with its own rows, columns,
diameter, spacing and rotation.

### 5.2 Editing a grid

Click inside a grid to select it. Handles appear:

* **Square corners:** move one corner (non-rigid; cells deform).
* **Edge midpoints:** resize along that axis while the opposite edge stays fixed.
* **Yellow circle:** rotate the grid (Shift snaps to 1°).
* **Centre diamond:** move the whole grid.
* **Round line ends:** move one end of a row or column line.
* **Line diamonds:** move a whole line.

Click a grid line to select it, then use **Delete line**. **Insert grid line** (TMA menu)
lets you draw an extra row or column line. The **Grids** tab of the TMA Grid Manager
holds the numeric settings: name, colour, rows and columns, core diameter, column and row
spacing, rotation, lock and visibility. It also has **Naming…**, **Duplicate**,
**Delete grid**, **Even spacing** and **Reset cores**. Arrow keys nudge the selected grid
or cores by one screen pixel (Shift: 10). Ctrl+Z / Ctrl+Y undo and redo every edit.
A **locked** grid cannot be changed by accident.

### 5.3 Correcting individual cores

The **expected grid cell** and the **actual core boundary** are separate objects. Click a
core to select it; Shift- or Ctrl-click adds more cores. You can then:

* **Move** it: drag a selected core. Only that core moves; it is marked user-corrected.
* **Resize** it: drag its handles (Shift keeps it circular), or type a diameter in the
  **Cores** tab.
* **Change its shape** (ellipse, rectangle, polygon), or use **Draw polygon** to trace
  irregular tissue (double-click or Enter to finish).
* **Exclude fragment:** draw a polygon to remove from the core.
* **Split** (draw a line across it) or **Merge** (convex hull of the selected regions).
* **Add a missing core region:** right-click an empty cell.
* **Set its status:** OK, Missing, Damaged, Folded or Insufficient tissue; Exclude or
  Include in analysis; Approve or Flag. These options are also in the right-click menu.
* **Reset to grid:** discard the corrections so the core follows its cell again.

A core whose position was corrected keeps its offset from its cell centre when the grid
is moved, rotated or reshaped.

**Analysis status** = Suitable only if the status is OK, the core is not excluded and it
has been approved. Otherwise it shows Pending review, Flagged, Excluded or Not suitable.
The *boundary area* is the area inside the core outline minus excluded fragments. It is
**not** a measured tissue area: that column stays "not measured" until a tissue
measurement module exists.

### 5.4 Identifiers and patient data

Use **Naming…** to set the template (`{row}{col}`, `{grid}_{row}{col}`,
`{slide}_{grid}_{row}{col}`, `Core{index}`…), letter or number labels for rows and
columns, the numbering origin (top-left, top-right, bottom-left, bottom-right), zero
padding and the first number. To rename a single core, edit its **Core ID** cell in the
table (it is then kept when the naming convention changes).

**Import…** (Cores tab, or File ▸ Import) reads a CSV/TSV or Excel file. The columns are
matched by name, in any order and with common synonyms: `grid`, `row`, `col`/`column`,
`core_id`, `patient_id`, `tissue_type`, `condition`, `comment`, `status`. A row can be
given as its label (B) or as a 1-based number. Without row and column, rows are matched
by an existing `core_id`. Several cores can share a patient ID.

### 5.5 Table and tree

The **Cores** tab lists every core and can be filtered by grid, independent cores,
flagged cores, or cores that are not suitable or still pending. Columns can be sorted.
Core ID, Patient ID, Status, Excluded, Review, Tissue type, Condition and Comments can be
edited. Selecting a row highlights the core on the slide; double-clicking zooms to it.
Selecting on the slide highlights the matching row and tree entry.

### 5.6 Review mode (Ctrl+R or the Review tab)

Choose the review list (all, unreviewed, flagged, or all except missing) and a fixed
magnification ("Fit core" or 5–40×). While the tab is open, these shortcuts work:
**N**/Space next, **P** previous, **A** approve, **X** exclude, **F** flag,
**B** edit boundary. With auto-advance on, the next core opens after each decision.
Comments are saved with Enter. A progress bar shows how many cores have been reviewed.

### 5.7 Display options (Display tab)

* Display mode: all overlays, grid and cores, grid lines only, core boundaries only,
  identifiers only, or the original image (Ctrl+H toggles overlays).
* Colours, thickness and opacity of grid lines and core boundaries.
* Label size; visibility of cells, cores, labels and missing-core markers.

Overlays never change the image data.

## 6. Exporting

### 6.1 Cores (Ctrl+Shift+E)

1. **Scope:** selected cores, the selected grid, all approved cores, or all cores. Cores
   marked missing or excluded are skipped unless you include them.
2. **Format:** PNG, TIFF or JPEG. **Downsample 1** means the native scanner resolution;
   higher values are averaged from the pyramid.
3. **Crop:** core boundary (ellipse or polygon minus excluded fragments; a binary mask,
   so pixels are never blended), grid cell, or bounding rectangle. The background outside
   the crop can be transparent (PNG/TIFF), white or black.
4. **Orientation:**
   * *original* – no resampling; exact source pixels.
   * *as displayed* – applies the current rotation and flips.
   * *grid-aligned* – straightens the grid.

   The last two resample the image with the interpolation you choose (bilinear by
   default), and this is recorded.
5. **Options:** use adjusted colours (as displayed; off by default), burn in a scale bar (calibrated slides only) and/or the core identifier.
   Set file names with a template (`{slide}_{grid}_{core}` → `Slide01_TMA01_A01.png`;
   also `{row}`, `{col}`, `{patient}`, `{index}`).

Each export folder also contains `<slide>_core_export_metadata.json` and a CSV file. They
record the source file, crop polygon and source box in level-0 coordinates, pyramid
level, effective downsample, µm/px and its source, orientation and interpolation, colour
management, background, mask method, burn-ins and status/review data.

### 6.2 Regions

* **Export current viewport** (Ctrl+E) or **Export region (draw)** (drag a rectangle).
  If the view is rotated, the axis-aligned bounding box is exported in the original
  slide orientation, without resampling.
* **Formats:** TIFF or BigTIFF (streamed tile by tile, so any size works with little
  memory; zlib, LZW, JPEG or no compression), PNG or JPEG (up to 300 megapixels).
* Optional: DPI metadata, ICC conversion, adjusted colours, scale bar and TMA outlines
  (PNG/JPEG only).
* A `.json` file with the same name records the provenance.

## 7. Projects, autosave and recovery

* **File ▸ Save project (Ctrl+S)** writes a `.gsproj` file (JSON). It stores slide paths
  (absolute and relative), rotation and view, grids with every line and corner, core
  boundaries and corrections, identifiers, patient data, status and review state,
  bookmarks, manual calibration, display settings and export preferences. The images are
  never copied.
* If a slide has moved, the project looks for it relative to the project file and
  otherwise asks you to locate it.
* A recovery copy is written every few minutes (Preferences). After a crash or power
  loss, the app offers to restore it at the next start.
* Grid import and export: File ▸ Export / Import ▸ TMA grids (JSON, complete) or grid
  geometry (CSV). Core tables can be exported as CSV or Excel.

## 8. Preferences and diagnostics

**Edit ▸ Preferences** sets:

* light or dark theme;
* tile cache size (default 768 MB; reduce it on computers with 8 GB of RAM or less);
* number of loader threads;
* optional OpenGL compositing;
* ICC colour management;
* zoom sensitivity;
* autosave interval;
* how areas without scanned data are shown.

**Tools ▸ Dependency diagnostics** lists the library versions and OpenGL availability.
Logs are written to **Help ▸ Open log folder**
(`%APPDATA%\GlycoSlide\GlycoSlide Viewer\logs` on Windows).

## 9. Keyboard reference

| Keys | Action |
|---|---|
| Ctrl+O / Ctrl+Shift+O | Open slide / project |
| Ctrl+S / Ctrl+Shift+S | Save project / save as |
| Ctrl+W | Close slide |
| Ctrl+Z / Ctrl+Y | Undo / redo (TMA edits) |
| Del | Delete selected cores, line or grid |
| Esc | Cancel the current tool; clear the selection |
| Ctrl+G | Create TMA grid (rectangle) |
| Ctrl+E / Ctrl+Shift+E | Export viewport / export cores |
| Ctrl+R | Review mode |
| Ctrl+H | Toggle TMA overlays |
| Ctrl+I | Toggle smooth interpolation |
| Ctrl+B | Add bookmark |
| F1 | Open this manual |
| F11 | Full-screen viewer |
| Ctrl+Shift+A | Image adjustments panel |
| F8 / F9 | Split comparison / show original |
| Ctrl+Alt+A / Ctrl+Alt+R | Adjustments on/off / reset adjustments |
