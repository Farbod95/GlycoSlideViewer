# Distributing GlycoSlide Viewer as a Windows program (no Python needed)

The people who **use** the viewer need no Python. They receive one of two files:

| File | For whom | How to use |
|---|---|---|
| `GlycoSlideViewer-Setup-<version>.exe` | Most users | Double-click → Next → Finish. Installs for the current user only, so **no administrator rights** are needed. Creates a Start-menu entry and optionally a desktop shortcut and the `.gsproj` file association. Uninstall via Windows Settings ▸ Apps. |
| `GlycoSlideViewer-<version>-portable-win64.zip` | Locked-down PCs, USB sticks, shared drives | Unzip anywhere, then double-click `GlycoSlideViewer\GlycoSlideViewer.exe`. Nothing is installed. |

Both contain the complete program: Python, Qt, OpenSlide (including MRXS support),
tifffile, OpenCV and all other libraries. Requirements: Windows 10 or 11, 64-bit. The
program works fully offline.

**Checking an installation:** Start menu ▸ *GlycoSlide Viewer self-test*, or run
`GlycoSlideViewer.exe --self-test`. It writes test slides into a temporary folder, opens
them with OpenSlide and tifffile, compares pixels, renders the viewer (rotated and with
adjustments), exports cores and saves a project, then shows PASS or FAIL for each step.

## Building the files (done once per version, by one person)

A Windows `.exe` has to be built **on Windows**. There are two ways.

### Option A – automatically on GitHub (recommended, free)

1. Create a GitHub repository (it can be private) and upload this folder, including the
   hidden `.github` folder.
2. Every push builds the program on a GitHub Windows machine. The workflow
   `.github/workflows/build-windows.yml`:
   1. runs the 82 automated tests;
   2. builds the `.exe` with PyInstaller;
   3. runs the **self-test of the built `.exe`**, and stops if it fails;
   4. creates the installer and the portable zip.
3. Download the files from **Actions ▸ latest run ▸ Artifacts**.
4. To publish a version, create a tag, e.g. `git tag v0.2.1 && git push --tags`. The
   files are then attached to a **GitHub Release**, so colleagues get a download link.

### Option B – on any Windows PC with Python

1. Install Python 3.12 (64-bit, tick "Add python.exe to PATH"). Optionally install
   Inno Setup 6 (free) to also get the installer.
2. Double-click `build_windows_exe.bat`. It installs the build tools, runs the tests,
   builds `dist\GlycoSlideViewer\GlycoSlideViewer.exe`, runs its self-test, and writes the
   portable zip and the installer to `dist\`.

Only this build PC needs Python. Copy the resulting files to the other computers.

## Things users may see

* **"Windows protected your PC" (SmartScreen):** the program is not code-signed. Click
  *More info ▸ Run anyway*. To remove the warning, sign the `.exe` and the installer
  with a code-signing certificate from your institution's IT (a `signtool` step can be
  added to the workflow).
* **Antivirus delays the first start:** PyInstaller programs are sometimes scanned in full
  on first launch. Later starts are faster. Ask IT to allow-list the install folder if
  necessary.
* **Size:** about 250–300 MB installed (mostly Qt and OpenCV); the installer is smaller.
* **Settings and logs** are stored per user in
  `%APPDATA%\GlycoSlide\GlycoSlide Viewer` and are kept when the program is updated.
  Updating means installing the new Setup over the old one.
