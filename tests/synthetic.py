"""Generate synthetic pyramidal slides for automated tests and benchmarks.

The image is procedural (computed tile by tile), so slides of several gigapixels
can be written without holding them in memory.  It depicts a rotated TMA-like
array of stained discs on a light background with a fine texture so that
pixel-exact comparisons and seam detection are meaningful.

These are SYNTHETIC images: they exercise the I/O and rendering code paths but do
not replace validation with real scanner files.
"""
from __future__ import annotations

import math
import sys

import numpy as np

TILE = 256


def tma_layout(width, height, rows=6, cols=8, angle_deg=4.0, missing=((1, 2), (4, 5))):
    cx0, cy0 = width / 2.0, height / 2.0
    pitch = min(width / (cols + 1.0), height / (rows + 1.0))
    r = pitch * 0.38
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    cores = []
    for i in range(rows):
        for j in range(cols):
            if (i, j) in missing:
                continue
            lx = (j - (cols - 1) / 2.0) * pitch
            ly = (i - (rows - 1) / 2.0) * pitch
            cores.append((i, j, cx0 + lx * ca - ly * sa, cy0 + lx * sa + ly * ca, r))
    return cores, pitch, r


def render(x0, y0, w, h, ds, width, height, cores):
    """RGB uint8 for level-coordinate region (x0,y0,w,h) at downsample ds."""
    ys = (np.arange(h, dtype=np.float64) + y0) * ds + (ds - 1) / 2.0
    xs = (np.arange(w, dtype=np.float64) + x0) * ds + (ds - 1) / 2.0
    X, Y = np.meshgrid(xs, ys)
    img = np.empty((h, w, 3), dtype=np.float64)
    img[..., 0] = 243.0
    img[..., 1] = 241.0
    img[..., 2] = 246.0
    # Deterministic fine texture (period 7/11 px at level 0) for seam/pixel checks.
    tex = ((X.astype(np.int64) * 7 + Y.astype(np.int64) * 13) % 23) - 11.0
    for (i, j, cx, cy, r) in cores:
        if cx + r < xs[0] or cx - r > xs[-1] or cy + r < ys[0] or cy - r > ys[-1]:
            continue
        d2 = (X - cx) ** 2 + (Y - cy) ** 2
        m = d2 <= r * r
        if not m.any():
            continue
        hue = (i * 8 + j) % 5
        base = np.array([[200, 90, 160], [150, 70, 150], [120, 60, 40], [210, 120, 170], [90, 60, 140]][hue], float)
        img[m] = base + tex[m][:, None] * 2.0
    img[(X >= width) | (Y >= height)] = 0
    return np.clip(img, 0, 255).astype(np.uint8)


def write_pyramid(path, width=20000, height=15000, compression="zlib", subifds=False, mpp=0.25,
                  levels=None, ome=False):
    import tifffile
    cores, _, _ = tma_layout(width, height)
    if levels is None:
        levels = []
        ds = 1
        while max(width, height) / ds >= 512 or ds == 1:
            levels.append(ds)
            ds *= 4
    dims = [(int(math.ceil(width / d)), int(math.ceil(height / d)), d) for d in levels]

    def tiles(lw, lh, d):
        for ty in range(0, lh, TILE):
            for tx in range(0, lw, TILE):
                t = np.zeros((TILE, TILE, 3), np.uint8)
                th, tw = min(TILE, lh - ty), min(TILE, lw - tx)
                t[:th, :tw] = render(tx, ty, tw, th, d, width, height, cores)
                yield t

    res = (1e4 / mpp, 1e4 / mpp) if mpp else None
    kw = dict(tile=(TILE, TILE), photometric="rgb", compression=compression)
    with tifffile.TiffWriter(path, bigtiff=True, ome=ome) as tw:
        lw, lh, d = dims[0]
        meta = None
        if ome:
            meta = {"axes": "YXS", "PhysicalSizeX": mpp, "PhysicalSizeY": mpp}
        tw.write(tiles(lw, lh, d), shape=(lh, lw, 3), dtype=np.uint8,
                 subifds=(len(dims) - 1) if subifds else None,
                 resolution=res, resolutionunit="CENTIMETER" if res else None,
                 metadata=meta, description=None if ome else f"Synthetic|MPP = {mpp}|AppMag = 40", **kw)
        for (lw, lh, d) in dims[1:]:
            tw.write(tiles(lw, lh, d), shape=(lh, lw, 3), dtype=np.uint8,
                     subfiletype=1, metadata=None, **kw)
    return cores


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "synthetic.tif"
    w = int(sys.argv[2]) if len(sys.argv) > 2 else 20000
    h = int(sys.argv[3]) if len(sys.argv) > 3 else 15000
    comp = sys.argv[4] if len(sys.argv) > 4 else "jpeg"
    write_pyramid(out, w, h, compression=comp)
    print("wrote", out)
