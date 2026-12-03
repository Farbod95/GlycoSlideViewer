"""Choose an image backend for a file and produce helpful diagnostics on failure."""
from __future__ import annotations

import logging
import os

from .base import SlideOpenError, SlideReader
from .mrxs import validate_mrxs
from .openslide_reader import OPENSLIDE_ERROR, OpenSlideReader, detect_vendor, openslide_available

log = logging.getLogger(__name__)

OPENSLIDE_EXT = {".mrxs", ".svs", ".ndpi", ".scn", ".vms", ".vmu", ".bif", ".svslide"}
TIFF_EXT = {".tif", ".tiff", ".btf", ".tf8", ".tf2"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp"}

FILE_FILTER = ("Whole-slide images (*.mrxs *.svs *.ndpi *.scn *.vms *.vmu *.bif *.tif *.tiff *.btf "
               "*.ome.tif *.ome.tiff *.png *.jpg *.jpeg *.bmp);;"
               "MRXS (*.mrxs);;Aperio SVS (*.svs);;Hamamatsu (*.ndpi *.vms *.vmu);;Leica SCN (*.scn);;"
               "Ventana BIF (*.bif);;TIFF / OME-TIFF / BigTIFF (*.tif *.tiff *.btf);;"
               "Images (*.png *.jpg *.jpeg *.bmp);;All files (*)")


def _ext(path: str) -> str:
    low = path.lower()
    if low.endswith(".ome.tif") or low.endswith(".ome.tiff"):
        return ".ome.tif"
    return os.path.splitext(low)[1]


def open_slide(path: str) -> SlideReader:
    if not os.path.exists(path):
        raise SlideOpenError("File not found.", [path])
    if not os.access(path, os.R_OK):
        raise SlideOpenError("The file is not readable (permission denied).", [path])
    ext = _ext(path)

    if ext == ".mrxs":
        rep = validate_mrxs(path)
        if not rep.ok:
            raise SlideOpenError("The MRXS slide cannot be opened.", rep.errors + rep.warnings)
        if not openslide_available():
            raise SlideOpenError("MRXS requires the OpenSlide library, which is not available.",
                                 [f"Import error: {OPENSLIDE_ERROR}",
                                  "Install: pip install openslide-python openslide-bin"])
        try:
            r = OpenSlideReader(path)
        except SlideOpenError as exc:
            exc.details.append("Companion directory structure looks valid; the data files may be "
                               "corrupted or use an unsupported variant.")
            raise
        r.properties.update({f"mrxs.{k}": v for k, v in rep.info.items()})
        return r

    if ext in OPENSLIDE_EXT:
        if not openslide_available():
            raise SlideOpenError(f"{ext} files require the OpenSlide library, which is not available.",
                                 [f"Import error: {OPENSLIDE_ERROR}"])
        return OpenSlideReader(path)

    if ext in TIFF_EXT or ext == ".ome.tif":
        errors = []
        # Vendor TIFFs (SVS saved as .tif, Philips, Ventana, generic tiled) -> OpenSlide first,
        # except OME-TIFF whose SubIFD pyramids are handled by tifffile.
        vendor = detect_vendor(path) if ext != ".ome.tif" else None
        if vendor:
            try:
                return OpenSlideReader(path)
            except SlideOpenError as exc:
                errors.append(f"OpenSlide: {exc}")
        from .tiff_reader import TiffReader
        try:
            return TiffReader(path)
        except SlideOpenError as exc:
            errors.append(f"tifffile: {exc.full_text()}")
            raise SlideOpenError("The TIFF file could not be opened.", errors) from exc

    if ext in IMAGE_EXT:
        from .image_reader import ImageReader
        return ImageReader(path)

    # Unknown extension: try OpenSlide detection, then tifffile, then Pillow.
    errors = []
    if detect_vendor(path):
        try:
            return OpenSlideReader(path)
        except SlideOpenError as exc:
            errors.append(f"OpenSlide: {exc}")
    raise SlideOpenError(f"Unsupported file type '{ext or '(none)'}'.", errors or [
        "Supported: MRXS, SVS, NDPI, SCN, VMS/VMU, BIF, TIFF/BigTIFF/OME-TIFF, PNG, JPEG, BMP."])
