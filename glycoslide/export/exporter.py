"""Export of image regions and individual TMA cores directly from the source slide.

Nothing is captured from the screen: pixels are read from the original pyramid.
Every export writes a JSON metadata record describing the source, coordinates,
calibration, resampling and burn-ins so that the processing is reproducible.

Integrity rules
* Native-resolution exports at the original orientation are pixel copies of level 0.
* Masks (core / polygon crops) are binary: a pixel is either the original value or
  the chosen background; no edge blending is applied.
* Any resampling (downsampling, rotation-corrected orientation) is recorded with the
  interpolation method used.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import math
import os
import re
from dataclasses import asdict, dataclass

import numpy as np

from .. import __version__

log = logging.getLogger(__name__)

MAX_INMEMORY_PIXELS = 300_000_000
INTERP = {"nearest": 0, "bilinear": 1, "bicubic": 2}   # cv2 flags INTER_NEAREST/LINEAR/CUBIC


class ExportCancelled(Exception):
    pass


@dataclass
class CoreExportOptions:
    fmt: str = "png"                  # png | tiff | jpeg
    downsample: float = 1.0           # 1 = native scanner resolution (level 0)
    crop: str = "core"                # core | cell | bbox
    background: str = "transparent"   # transparent | white | black
    margin_px: float = 0.0            # extra level-0 px around the crop
    orientation: str = "original"     # original | view | grid
    interpolation: str = "bilinear"   # used only when orientation requires resampling
    colour_managed: bool = True       # apply embedded ICC profile (if any)
    scale_bar: bool = False
    label: bool = False
    jpeg_quality: int = 95
    tiff_compression: str = "zlib"    # none | zlib | lzw | jpeg
    write_dpi: bool = True
    filename_template: str = "{slide}_{grid}_{core}"
    include_missing: bool = False
    include_excluded: bool = False
    adjusted: bool = False            # apply the slide's display adjustments to the export copy

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "CoreExportOptions":
        o = cls()
        for k, v in (d or {}).items():
            if hasattr(o, k):
                setattr(o, k, v)
        return o


def sanitize(name: str) -> str:
    name = re.sub(r"[^\w.\- ]+", "_", str(name)).strip(" ._")
    return name or "unnamed"


def _effective_level(reader, downsample: float) -> tuple[int, float]:
    lvl = reader.best_level_for_downsample(max(1.0, downsample))
    return lvl, reader.level_downsamples[lvl]


def read_slide_region(reader, x0: float, y0: float, x1: float, y1: float, downsample: float,
                      colour_managed: bool) -> tuple[np.ndarray, dict]:
    """Read level-0 box [x0,x1)x[y0,y1) at *downsample*; returns RGBA and provenance."""
    import cv2
    W0, H0 = reader.dimensions
    x0, y0 = max(0, int(math.floor(x0))), max(0, int(math.floor(y0)))
    x1, y1 = min(W0, int(math.ceil(x1))), min(H0, int(math.ceil(y1)))
    if x1 <= x0 or y1 <= y0:
        raise ValueError("The region lies outside the slide.")
    lvl, lds = _effective_level(reader, downsample)
    lx0, ly0 = int(math.floor(x0 / lds)), int(math.floor(y0 / lds))
    lx1, ly1 = int(math.ceil(x1 / lds)), int(math.ceil(y1 / lds))
    arr = reader.read_region(lvl, lx0, ly0, lx1 - lx0, ly1 - ly0, colour_managed=colour_managed)
    # the box actually covered by the level pixels that were read
    cx0, cy0, cx1, cy1 = lx0 * lds, ly0 * lds, lx1 * lds, ly1 * lds
    prov = {"read_level": lvl, "level_downsample": lds, "level_box": [lx0, ly0, lx1, ly1],
            "level0_box": [cx0, cy0, cx1, cy1], "resampling": None}
    if abs(downsample - lds) > 1e-6:
        ow = max(1, int(round((cx1 - cx0) / downsample)))
        oh = max(1, int(round((cy1 - cy0) / downsample)))
        arr = cv2.resize(arr, (ow, oh), interpolation=cv2.INTER_AREA)
        prov["resampling"] = f"area averaging from level {lvl} (downsample {lds:g}) to {downsample:g}"
    prov["effective_downsample"] = (cx1 - cx0) / arr.shape[1]
    return arr, prov


def _mask(shape_hw, polys_out, holes_out) -> np.ndarray:
    import cv2
    m = np.zeros(shape_hw, np.uint8)
    S = 16
    for p in polys_out:
        cv2.fillPoly(m, [np.round(np.asarray(p) * S).astype(np.int32)], 255, lineType=cv2.LINE_8, shift=4)
    for p in holes_out:
        cv2.fillPoly(m, [np.round(np.asarray(p) * S).astype(np.int32)], 0, lineType=cv2.LINE_8, shift=4)
    return m


def _composite(rgba: np.ndarray, background: str, allow_alpha: bool) -> np.ndarray:
    if background == "transparent" and allow_alpha:
        out = rgba.copy()
        out[out[..., 3] == 0, :3] = 0
        return out
    bg = (0, 0, 0) if background == "black" else (255, 255, 255)
    rgb = rgba[..., :3].copy()
    rgb[rgba[..., 3] == 0] = bg
    return rgb


def _burn_in(img: np.ndarray, mpp_out: float | None, label: str | None, scale_bar: bool) -> np.ndarray:
    from PIL import Image, ImageDraw, ImageFont
    mode = "RGBA" if img.shape[2] == 4 else "RGB"
    im = Image.fromarray(img, mode)
    dr = ImageDraw.Draw(im)
    h, w = img.shape[:2]
    fs = max(10, int(min(w, h) * 0.045))
    try:
        font = ImageFont.load_default(size=fs)
    except TypeError:  # Pillow < 10.1
        font = ImageFont.load_default()
    fill = (0, 0, 0, 255) if mode == "RGBA" else (0, 0, 0)
    white = (255, 255, 255, 255) if mode == "RGBA" else (255, 255, 255)
    if label:
        dr.text((fs // 2, fs // 2), label, fill=white, font=font, stroke_width=max(1, fs // 8), stroke_fill=fill)
    if scale_bar and mpp_out:
        from ..render.overlays import nice_length
        target = mpp_out * w * 0.25
        L = nice_length(target)
        if L > mpp_out * w * 0.6:
            L = L / 2
        px = L / mpp_out
        x1 = w - fs
        x0 = x1 - px
        y = h - fs
        bh = max(2, fs // 4)
        dr.rectangle([x0 - 1, y - 1, x1 + 1, y + bh + 1], fill=fill)
        dr.rectangle([x0, y, x1, y + bh], fill=white)
        txt = f"{L / 1000:g} mm" if L >= 1000 else f"{L:g} µm"
        tw = dr.textlength(txt, font=font)
        dr.text(((x0 + x1) / 2 - tw / 2, y - fs * 1.3), txt, fill=white, font=font,
                stroke_width=max(1, fs // 8), stroke_fill=fill)
    return np.asarray(im)


def save_image(path: str, img: np.ndarray, fmt: str, mpp_out: float | None, opts: CoreExportOptions,
               description: str = "") -> None:
    fmt = fmt.lower()
    dpi = (25400.0 / mpp_out) if (mpp_out and opts.write_dpi) else None
    if fmt == "tiff":
        import tifffile
        comp = None if opts.tiff_compression == "none" else opts.tiff_compression
        kw = {}
        if comp == "jpeg":
            kw["compressionargs"] = {"level": int(opts.jpeg_quality)}
            if img.shape[2] == 4:
                img = img[..., :3]
        res = (1e4 / mpp_out, 1e4 / mpp_out) if (mpp_out and opts.write_dpi) else None
        tifffile.imwrite(path, img, photometric="rgb", compression=comp,
                         extrasamples=[2] if img.shape[2] == 4 else None,
                         resolution=res, resolutionunit="CENTIMETER" if res else None,
                         description=description or None, bigtiff=img.nbytes > 3_500_000_000,
                         tile=(256, 256) if img.shape[0] * img.shape[1] > 4_000_000 else None, **kw)
        return
    from PIL import Image
    im = Image.fromarray(img, "RGBA" if img.shape[2] == 4 else "RGB")
    kw = {}
    if dpi:
        kw["dpi"] = (dpi, dpi)
    if fmt == "jpeg":
        if im.mode == "RGBA":
            im = im.convert("RGB")
        im.save(path, "JPEG", quality=int(opts.jpeg_quality), subsampling=0, **kw)
    else:
        from PIL import PngImagePlugin
        info = PngImagePlugin.PngInfo()
        if description:
            info.add_text("Description", description)
        im.save(path, "PNG", pnginfo=info, **kw)


# ===================================================================================== cores
def core_crop_geometry(doc, core, crop: str):
    """Return (outer polygon, holes) in level-0 coordinates for a crop mode."""
    g = doc.tma.grid_of(core)
    if crop == "cell" and g is not None and core.row is not None and core.col is not None:
        return np.asarray(g.cell_polygon(core.row, core.col, 4)), []
    if crop == "bbox":
        x0, y0, x1, y1 = core.bbox()
        return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float), []
    return core.polygon(180), [np.asarray(e, float) for e in core.exclusions]


def orientation_matrix(doc, core, opts: CoreExportOptions, view_state) -> tuple[np.ndarray | None, str]:
    """2x2 linear map (no scale) for rotation-corrected exports, or None."""
    if opts.orientation == "view" and view_state is not None:
        t = math.radians(view_state.rotation)
        c, s = math.cos(t), math.sin(t)
        fx = -1.0 if view_state.flip_h else 1.0
        fy = -1.0 if view_state.flip_v else 1.0
        M = np.array([[c * fx, -s * fy], [s * fx, c * fy]])
        if np.allclose(M, np.eye(2)):
            return None, "original"
        return M, f"as displayed (rotation {view_state.rotation:g}°, flipH={view_state.flip_h}, flipV={view_state.flip_v})"
    if opts.orientation == "grid":
        g = doc.tma.grid_of(core)
        if g is None or abs(g.angle) < 1e-9:
            return None, "original"
        t = math.radians(-g.angle)
        return np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]]), \
            f"grid-aligned (rotation {-g.angle:.3f}°)"
    return None, "original"


def export_core(doc, core, out_path: str, opts: CoreExportOptions, view_state=None) -> dict:
    import cv2
    reader = doc.reader
    poly, holes = core_crop_geometry(doc, core, opts.crop)
    m = opts.margin_px
    x0, y0 = poly[:, 0].min() - m, poly[:, 1].min() - m
    x1, y1 = poly[:, 0].max() + m, poly[:, 1].max() + m
    W0, H0 = reader.dimensions
    if x1 <= 0 or y1 <= 0 or x0 >= W0 or y0 >= H0:
        raise ValueError("Core lies outside the slide.")
    ds = max(1.0, float(opts.downsample))
    if (x1 - x0) * (y1 - y0) / (ds * ds) > MAX_INMEMORY_PIXELS:
        raise ValueError("Core crop is too large for a single image; increase the downsample.")
    rgba, prov = read_slide_region(reader, x0, y0, x1, y1, ds, opts.colour_managed)
    adj = getattr(doc, "adjustments", None)
    use_adj = bool(opts.adjusted and adj is not None and adj.active)
    if use_adj:  # point operation applied to the export copy (after downsampling, before rotation)
        rgba = adj.apply(rgba)
    bx0, by0 = prov["level0_box"][:2]
    eff = prov["effective_downsample"]
    h, w = rgba.shape[:2]

    def to_out(p):
        return (np.asarray(p, float) - [bx0, by0]) / eff

    if opts.crop != "bbox" or holes:
        mk = _mask((h, w), [to_out(poly)] if opts.crop != "bbox" else
                   [np.array([[0, 0], [w, 0], [w, h], [0, h]], float)], [to_out(hp) for hp in holes])
        rgba = rgba.copy()
        rgba[..., 3] = np.minimum(rgba[..., 3], mk)
    M, orient_desc = orientation_matrix(doc, core, opts, view_state)
    interp = None
    if M is not None:
        # rotate (and flip) about the centre into an enlarged canvas
        corners = np.array([[0, 0], [w, 0], [w, h], [0, h]], float) - [w / 2, h / 2]
        rc = corners @ M.T
        nw = int(math.ceil(rc[:, 0].max() - rc[:, 0].min()))
        nh = int(math.ceil(rc[:, 1].max() - rc[:, 1].min()))
        A = np.hstack([M, (np.array([nw / 2, nh / 2]) - M @ np.array([w / 2, h / 2]))[:, None]])
        flag = INTERP.get(opts.interpolation, 1)
        rgb = cv2.warpAffine(np.ascontiguousarray(rgba[..., :3]), A, (nw, nh), flags=flag,
                             borderMode=cv2.BORDER_REPLICATE)
        alpha = cv2.warpAffine(np.ascontiguousarray(rgba[..., 3]), A, (nw, nh), flags=cv2.INTER_NEAREST,
                               borderValue=0)
        rgba = np.dstack([rgb, alpha])
        ys, xs = np.nonzero(alpha)
        if len(xs):
            rgba = rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        interp = f"{opts.interpolation} (OpenCV warpAffine); mask transformed with nearest neighbour"
    allow_alpha = opts.fmt in ("png", "tiff") and not (opts.fmt == "tiff" and opts.tiff_compression == "jpeg")
    bg = opts.background if (opts.background != "transparent" or allow_alpha) else "white"
    img = _composite(rgba, bg, allow_alpha)
    cal = doc.calibration
    mpp_out = cal.mpp * eff if cal.valid else None
    burn = []
    if opts.scale_bar and mpp_out:
        burn.append("scale bar")
    if opts.label:
        burn.append("core identifier")
    if burn:
        img = _burn_in(img, mpp_out, core.label if opts.label else None, bool(opts.scale_bar and mpp_out))
    g = doc.tma.grid_of(core)
    meta = {
        "file": os.path.basename(out_path),
        "core_id": core.label, "core_uid": core.uid, "grid": g.name if g else None,
        "grid_uid": core.grid_id, "row": core.row, "col": core.col,
        "row_label": g.naming.row_label(core.row, g.rows) if (g and core.row is not None) else None,
        "col_label": g.naming.col_label(core.col, g.cols) if (g and core.col is not None) else None,
        "patient_id": core.patient_id, "tissue_type": core.tissue_type, "condition": core.condition,
        "status": core.status, "excluded": core.excluded, "review": core.review,
        "analysis_status": core.analysis_status(), "comment": core.comment,
        "crop": opts.crop, "crop_polygon_level0": np.round(poly, 3).tolist(),
        "excluded_fragments_level0": [np.round(hh, 3).tolist() for hh in holes],
        "core_shape": core.shape, "core_user_corrected": core.modified,
        "source_box_level0": prov["level0_box"], "read_level": prov["read_level"],
        "level_downsample": prov["level_downsample"], "effective_downsample": eff,
        "downsampling": prov["resampling"], "orientation": orient_desc, "rotation_interpolation": interp,
        "slide_view_rotation_deg": view_state.rotation if view_state is not None else None,
        "output_size_px": [int(img.shape[1]), int(img.shape[0])],
        "output_um_per_px": mpp_out, "calibration_source": cal.source,
        "background": bg, "mask": "binary polygon rasterisation (no anti-aliasing)" if opts.crop != "bbox" else None,
        "colour_management": ("embedded ICC -> sRGB" if (opts.colour_managed and doc.reader.icc_profile)
                              else "none"),
        "display_adjustments": (adj.to_dict() | {"summary": adj.describe(),
                                "order": "applied after downsampling, before rotation and masking"})
                               if use_adj else "none (original colours)",
        "burned_in": burn, "format": opts.fmt,
    }
    save_image(out_path, img, opts.fmt, mpp_out, opts,
               description=json.dumps({"software": f"GlycoSlide Viewer {__version__}", "source": doc.path,
                                       "core_id": core.label, "source_box_level0": prov["level0_box"],
                                       "effective_downsample": eff}))
    return meta


def core_filename(doc, core, opts: CoreExportOptions, index: int) -> str:
    g = doc.tma.grid_of(core)
    ext = {"png": ".png", "tiff": ".tiff", "jpeg": ".jpg"}[opts.fmt]
    try:
        name = opts.filename_template.format(
            slide=doc.name, grid=g.name if g else "loose", core=core.label or f"core{index + 1}",
            row=(g.naming.row_label(core.row, g.rows) if g and core.row is not None else ""),
            col=(g.naming.col_label(core.col, g.cols) if g and core.col is not None else ""),
            patient=core.patient_id or "", index=index + 1)
    except (KeyError, IndexError, ValueError):
        name = f"{doc.name}_{core.label}"
    return sanitize(name) + ext


def export_cores(doc, cores, out_dir: str, opts: CoreExportOptions, view_state=None,
                 progress=None, cancelled=None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    records, skipped, errors = [], [], []
    used = set()
    todo = []
    for k in cores:
        if k.status == "missing" and not opts.include_missing:
            skipped.append({"core_id": k.label, "reason": "marked missing"})
            continue
        if k.excluded and not opts.include_excluded:
            skipped.append({"core_id": k.label, "reason": "excluded from analysis"})
            continue
        todo.append(k)
    for i, k in enumerate(todo):
        if cancelled and cancelled():
            raise ExportCancelled()
        fn = core_filename(doc, k, opts, i)
        base, ext = os.path.splitext(fn)
        n = 2
        while fn.lower() in used:
            fn = f"{base}_{n}{ext}"
            n += 1
        used.add(fn.lower())
        try:
            records.append(export_core(doc, k, os.path.join(out_dir, fn), opts, view_state))
        except Exception as exc:
            log.exception("Export of core %s failed", k.label)
            errors.append({"core_id": k.label, "error": str(exc)})
        if progress:
            progress(i + 1, len(todo))
    meta = {
        "software": f"GlycoSlide Viewer {__version__}",
        "exported": _dt.datetime.now().isoformat(timespec="seconds"),
        "source_image": doc.path, "source_format": doc.reader.format_name,
        "level0_dimensions": list(doc.reader.dimensions),
        "calibration": {"um_per_px_x": doc.calibration.mpp_x, "um_per_px_y": doc.calibration.mpp_y,
                        "source": doc.calibration.source},
        "slide_view_rotation_deg": view_state.rotation if view_state is not None else None,
        "options": opts.to_dict(),
        "cores": records, "skipped": skipped, "errors": errors,
        "note": "Research use only. Pixels were read from the source image, not captured from the screen.",
    }
    with open(os.path.join(out_dir, f"{sanitize(doc.name)}_core_export_metadata.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1, ensure_ascii=False)
    _write_csv(os.path.join(out_dir, f"{sanitize(doc.name)}_core_export.csv"), records)
    return meta


def _write_csv(path, records) -> None:
    import csv
    cols = ["file", "core_id", "grid", "row_label", "col_label", "patient_id", "tissue_type", "condition",
            "status", "excluded", "review", "analysis_status", "source_box_level0", "effective_downsample",
            "output_size_px", "output_um_per_px", "orientation", "comment"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in records:
            w.writerow([json.dumps(r.get(c)) if isinstance(r.get(c), list) else r.get(c) for c in cols])


# ===================================================================================== regions
@dataclass
class RegionExportOptions:
    fmt: str = "tiff"               # png | jpeg | tiff | bigtiff
    downsample: float = 1.0
    colour_managed: bool = True
    tiff_compression: str = "zlib"
    jpeg_quality: int = 95
    write_dpi: bool = True
    background: str = "white"       # for missing (transparent) slide regions: white | black | transparent
    scale_bar: bool = False
    overlays: bool = False          # burn TMA grid/core outlines (PNG/JPEG only)
    adjusted: bool = False          # apply the slide's display adjustments to the exported copy


def export_region(doc, box, out_path: str, opts: RegionExportOptions, progress=None, cancelled=None,
                  overlay_fn=None) -> dict:
    """Export the level-0 box (x0, y0, x1, y1) from the source image.

    TIFF/BigTIFF are streamed tile by tile, so arbitrarily large regions can be exported
    with bounded memory.  PNG/JPEG are assembled in memory (limited size).
    """
    reader = doc.reader
    W0, H0 = reader.dimensions
    x0, y0, x1, y1 = box
    x0, y0 = max(0, int(math.floor(x0))), max(0, int(math.floor(y0)))
    x1, y1 = min(W0, int(math.ceil(x1))), min(H0, int(math.ceil(y1)))
    if x1 <= x0 or y1 <= y0:
        raise ValueError("The region lies outside the slide.")
    ds = max(1.0, float(opts.downsample))
    ow, oh = max(1, int(round((x1 - x0) / ds))), max(1, int(round((y1 - y0) / ds)))
    cal = doc.calibration
    mpp_out = cal.mpp * ((x1 - x0) / ow) if cal.valid else None
    lvl, lds = _effective_level(reader, ds)
    fmt = opts.fmt.lower()
    adj = getattr(doc, "adjustments", None)
    use_adj = bool(opts.adjusted and adj is not None and adj.active)
    copt = CoreExportOptions(fmt="tiff" if fmt in ("tiff", "bigtiff") else fmt, tiff_compression=opts.tiff_compression,
                             jpeg_quality=opts.jpeg_quality, write_dpi=opts.write_dpi)
    meta = {
        "software": f"GlycoSlide Viewer {__version__}",
        "exported": _dt.datetime.now().isoformat(timespec="seconds"),
        "source_image": doc.path, "region_level0": [x0, y0, x1, y1], "output_size_px": [ow, oh],
        "downsample": (x1 - x0) / ow, "read_level": lvl, "level_downsample": lds,
        "resampling": None if abs(ds - lds) < 1e-6 else "area averaging (OpenCV INTER_AREA), per output tile",
        "output_um_per_px": mpp_out, "calibration_source": cal.source,
        "colour_management": ("embedded ICC -> sRGB" if (opts.colour_managed and reader.icc_profile) else "none"),
        "display_adjustments": adj.to_dict() | {"summary": adj.describe()} if use_adj else "none (original colours)",
        "format": fmt, "compression": opts.tiff_compression if "tiff" in fmt else None,
        "burned_in": [], "orientation": "original slide orientation",
    }
    if fmt in ("tiff", "bigtiff"):
        import tifffile
        T = 512
        nty, ntx = (oh + T - 1) // T, (ow + T - 1) // T
        total = nty * ntx
        allow_alpha = opts.background == "transparent" and opts.tiff_compression != "jpeg"
        spp = 4 if allow_alpha else 3

        def tiles():
            n = 0
            for ty in range(nty):
                for tx in range(ntx):
                    if cancelled and cancelled():
                        raise ExportCancelled()
                    ox0, oy0 = tx * T, ty * T
                    tw, th = min(T, ow - ox0), min(T, oh - oy0)
                    sx0 = x0 + ox0 * (x1 - x0) / ow
                    sy0 = y0 + oy0 * (y1 - y0) / oh
                    sx1 = x0 + (ox0 + tw) * (x1 - x0) / ow
                    sy1 = y0 + (oy0 + th) * (y1 - y0) / oh
                    rgba = _read_exact(reader, lvl, lds, sx0, sy0, sx1, sy1, tw, th, opts.colour_managed)
                    if use_adj:
                        rgba = adj.apply(rgba)
                    out = np.zeros((T, T, spp), np.uint8)
                    out[:th, :tw] = _composite(rgba, opts.background, allow_alpha)
                    n += 1
                    if progress:
                        progress(n, total)
                    yield out

        res = (1e4 / mpp_out, 1e4 / mpp_out) if (mpp_out and opts.write_dpi) else None
        comp = None if opts.tiff_compression == "none" else opts.tiff_compression
        kw = {"compressionargs": {"level": int(opts.jpeg_quality)}} if comp == "jpeg" else {}
        tifffile.imwrite(out_path, tiles(), shape=(oh, ow, spp), dtype=np.uint8, tile=(T, T),
                         photometric="rgb", compression=comp, extrasamples=[2] if spp == 4 else None,
                         bigtiff=(fmt == "bigtiff" or ow * oh * spp > 3_500_000_000),
                         resolution=res, resolutionunit="CENTIMETER" if res else None,
                         description=json.dumps({"software": meta["software"], "source": doc.path,
                                                 "region_level0": meta["region_level0"]}), **kw)
    else:
        if ow * oh > MAX_INMEMORY_PIXELS:
            raise ValueError(f"{ow}×{oh} px is too large for {fmt.upper()}; use TIFF/BigTIFF or a larger downsample.")
        rgba = _read_exact(reader, lvl, lds, x0, y0, x1, y1, ow, oh, opts.colour_managed)
        if use_adj:
            rgba = adj.apply(rgba)
        allow_alpha = fmt == "png" and opts.background == "transparent"
        img = _composite(rgba, opts.background, allow_alpha)
        if opts.overlays and overlay_fn is not None:
            img = overlay_fn(img, (x0, y0, x1, y1))
            meta["burned_in"].append("TMA overlays")
        if opts.scale_bar and mpp_out:
            img = _burn_in(img, mpp_out, None, True)
            meta["burned_in"].append("scale bar")
        if progress:
            progress(1, 1)
        save_image(out_path, img, fmt, mpp_out, copt, description=json.dumps({"source": doc.path,
                                                                              "region_level0": [x0, y0, x1, y1]}))
    with open(out_path + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    return meta


def _read_exact(reader, lvl, lds, sx0, sy0, sx1, sy1, tw, th, cm) -> np.ndarray:
    """Read level-0 box [sx0,sx1)x[sy0,sy1) resampled to (tw, th)."""
    import cv2
    lx0, ly0 = int(math.floor(sx0 / lds)), int(math.floor(sy0 / lds))
    lx1, ly1 = int(math.ceil(sx1 / lds)), int(math.ceil(sy1 / lds))
    arr = reader.read_region(lvl, lx0, ly0, max(1, lx1 - lx0), max(1, ly1 - ly0), colour_managed=cm)
    if arr.shape[1] != tw or arr.shape[0] != th:
        arr = cv2.resize(arr, (tw, th), interpolation=cv2.INTER_AREA)
    return arr


def draw_overlays_on_export(doc, display_cores: bool = True):
    """Return a function that burns TMA outlines into an exported region image."""
    import cv2

    def fn(img, box):
        x0, y0, x1, y1 = box
        sx = img.shape[1] / (x1 - x0)
        sy = img.shape[0] / (y1 - y0)
        out = np.ascontiguousarray(img.copy())
        th = max(1, int(round(min(img.shape[:2]) / 600)))

        def pts(p):
            q = (np.asarray(p, float) - [x0, y0]) * [sx, sy]
            return np.round(q).astype(np.int32).reshape(-1, 1, 2)
        for g in doc.tma.grids:
            if not g.visible:
                continue
            c = tuple(int(g.color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
            if out.shape[2] == 4:
                c = c + (255,)
            cv2.polylines(out, [pts(g.corners)], True, c, th, cv2.LINE_AA)
            for ci in range(1, g.cols):
                cv2.polylines(out, [pts(g.col_line_xy(ci))], False, c, th, cv2.LINE_AA)
            for r in range(1, g.rows):
                cv2.polylines(out, [pts(g.row_line_xy(r))], False, c, th, cv2.LINE_AA)
            if display_cores:
                for k in g.cores:
                    if k.status != "missing":
                        cv2.polylines(out, [pts(k.polygon(72))], True, c, th, cv2.LINE_AA)
        return out
    return fn
