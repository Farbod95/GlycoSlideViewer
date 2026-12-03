# PyInstaller spec for GlycoSlide Viewer (one-folder build).
# Build:  pyinstaller --noconfirm packaging/glycoslide.spec
# Output: dist/GlycoSlideViewer/GlycoSlideViewer(.exe)
import os
from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
datas, binaries, hidden = [], [], []
# OpenSlide native library shipped by the openslide-bin wheel (libopenslide-1.dll / .so.1 / .dylib).
# Added explicitly because versioned names such as libopenslide.so.1 are missed by collect_dynamic_libs.
import glob
import openslide_bin
_osb = os.path.dirname(openslide_bin.__file__)
for f in glob.glob(os.path.join(_osb, "*")):
    if any(t in os.path.basename(f) for t in (".dll", ".so", ".dylib")):
        binaries.append((f, "openslide_bin"))
binaries += collect_dynamic_libs("openslide_bin")
for pkg in ("imagecodecs", "zarr", "numcodecs", "tifffile"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass
hidden += collect_submodules("openslide") + ["openpyxl", "psutil", "cv2"]
datas += [(os.path.join(ROOT, "docs"), "docs"), (os.path.join(ROOT, "README.md"), "."),
          (os.path.join(ROOT, "glycoslide", "resources"), os.path.join("glycoslide", "resources"))]

# Version shown in Windows Explorer (file properties), taken from glycoslide/__init__.py
import re
import sys
_ver = re.search(r'__version__ = "([^"]+)"', open(os.path.join(ROOT, "glycoslide", "__init__.py")).read()).group(1)
_nums = tuple(int(x) for x in (_ver.split(".") + ["0", "0", "0"])[:4])
version_file = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                     VarFileInfo, VarStruct, VSVersionInfo)
    version_file = VSVersionInfo(
        ffi=FixedFileInfo(filevers=_nums, prodvers=_nums),
        kids=[StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "GlycoSlide"),
            StringStruct("FileDescription", "GlycoSlide Viewer - whole-slide image viewer (research use only)"),
            StringStruct("FileVersion", _ver), StringStruct("ProductName", "GlycoSlide Viewer"),
            StringStruct("ProductVersion", _ver), StringStruct("OriginalFilename", "GlycoSlideViewer.exe")])]),
              VarFileInfo([VarStruct("Translation", [1033, 1200])])])
ICON = os.path.join(ROOT, "packaging", "glycoslide.ico")

a = Analysis([os.path.join(ROOT, "glycoslide", "__main__.py")], pathex=[ROOT], binaries=binaries, datas=datas,
             hiddenimports=hidden, excludes=["tkinter", "matplotlib", "pkg_resources", "setuptools", "IPython", "pytest", "PySide6.QtPdf", "PySide6.Qt3DRender", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtWebEngineWidgets", "PySide6.QtQuick3D", "PySide6.QtLocation", "PySide6.QtBluetooth", "PySide6.Qt3DCore", "PySide6.QtWebEngineCore",
                                             "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia"],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="GlycoSlideViewer", console=False,
          disable_windowed_traceback=False, upx=False, icon=ICON, version=version_file)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="GlycoSlideViewer")
