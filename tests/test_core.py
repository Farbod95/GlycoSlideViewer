"""Geometry, cache, readers, MRXS diagnostics."""
import math
import os

import numpy as np
import pytest

from glycoslide.core.geometry import ViewState, ViewTransform, normalize_angle
from glycoslide.io.base import SlideOpenError
from glycoslide.io.factory import open_slide
from glycoslide.io.mrxs import validate_mrxs
from glycoslide.render.cache import TileCache
from synthetic import render


# ----------------------------------------------------------------------------- geometry
@pytest.mark.parametrize("rot", [0, 33.3, -90, 179.9, 45])
@pytest.mark.parametrize("fh,fv", [(False, False), (True, False), (False, True), (True, True)])
def test_transform_roundtrip(rot, fh, fv):
    vt = ViewTransform(ViewState(1234.5, 987.6, 0.37, rot, fh, fv), 800, 600)
    pts = np.random.default_rng(1).uniform(-5000, 20000, (50, 2))
    back = vt.to_slide_array(vt.to_view_array(pts))
    assert np.allclose(back, pts, atol=1e-6)
    # centre maps to viewport centre
    assert np.allclose(vt.to_view(1234.5, 987.6), (400, 300))


def test_zoom_keeps_cursor_point_and_rotation_keeps_centre():
    vt = ViewTransform(ViewState(1000, 1000, 0.5, 27.0), 800, 600)
    p = vt.to_slide(123, 456)
    vt.zoom_at(3.7, 123, 456, 1e-4, 100)
    assert np.allclose(vt.to_slide(123, 456), p, atol=1e-6)
    c = vt.to_slide(400, 300)
    vt.set_rotation(-61.4)
    assert np.allclose(vt.to_slide(400, 300), c, atol=1e-6)
    assert math.isclose(vt.state.scale, 1.85)


def test_normalize_angle():
    assert normalize_angle(190) == -170
    assert normalize_angle(-180) == 180
    assert normalize_angle(360) == 0


def test_pan_moves_content_with_mouse():
    vt = ViewTransform(ViewState(500, 500, 2.0, 30.0, True, False), 800, 600)
    p = vt.to_slide(100, 100)
    vt.pan_view(25, -40)
    assert np.allclose(vt.to_view(*p), (125, 60))


# ----------------------------------------------------------------------------- cache
def test_lru_cache_byte_budget():
    c = TileCache(1000)
    for i in range(5):
        c.put(i, f"v{i}", 300)
    assert len(c) == 3 and c.used_bytes == 900
    assert c.get(0) is None and c.get(4) == "v4"
    c.get(2)                     # touch -> most recent
    c.put(9, "x", 300)           # evicts 3 (least recently used)
    assert c.peek(3) is None and c.peek(2) == "v2"
    c.set_max_bytes(300)
    assert len(c) == 1


# ----------------------------------------------------------------------------- readers
@pytest.mark.parametrize("key,backend", [("generic", "OpenSlide"), ("ome", "tifffile")])
def test_pyramid_readers_exact_pixels(slides, key, backend):
    r = open_slide(slides[key])
    assert r.backend_name == backend
    assert r.dimensions == (8000, 6000)
    assert r.level_count >= 2
    assert r.calibration.valid and abs(r.calibration.mpp - 0.25) < 1e-9
    cores = slides["cores"][0]
    for (x, y, w, h) in [(0, 0, 300, 200), (3901, 2777, 513, 257), (7900, 5950, 100, 50)]:
        a = r.read_region(0, x, y, w, h)
        assert a.shape == (h, w, 4)
        assert np.array_equal(a[..., :3], render(x, y, w, h, 1, 8000, 6000, cores))
        assert (a[..., 3] == 255).all()
    # out of bounds -> transparent
    b = r.read_region(0, 7990, 5990, 20, 20)
    assert b[0, 0, 3] == 255 and b[-1, -1, 3] == 0
    r.close()


def test_single_level_tiff_virtual_levels(slides):
    r = open_slide(slides["flat"])
    assert r.backend_name == "tifffile"
    assert r.level_count > 1 and r.level_downsamples[1] == 2.0
    a = r.read_region(0, 100, 50, 64, 32)
    assert np.array_equal(a[..., :3], slides["flat_array"][50:82, 100:164])
    lv = r.read_region(1, 0, 0, 10, 10)
    exp = slides["flat_array"][:20, :20].reshape(10, 2, 10, 2, 3).mean(axis=(1, 3))
    assert np.abs(lv[..., :3].astype(float) - exp).max() <= 1.0
    assert not r.calibration.valid  # no calibration metadata -> uncalibrated
    r.close()


def test_png_reader(slides):
    r = open_slide(slides["png"])
    assert r.backend_name == "Pillow"
    a = r.read_region(0, 10, 20, 30, 40)
    assert np.array_equal(a[..., :3], slides["png_array"][20:60, 10:40])
    assert not r.calibration.valid


def test_threaded_reads_consistent(slides):
    from concurrent.futures import ThreadPoolExecutor
    for key in ("generic", "ome", "jpeg"):
        r = open_slide(slides[key])
        ref = r.read_region(0, 1000, 1000, 256, 256)

        def job(_):
            return r.read_region(0, 1000, 1000, 256, 256)
        with ThreadPoolExecutor(8) as ex:
            outs = list(ex.map(job, range(32)))
        assert all(np.array_equal(o, ref) for o in outs)
        r.close()


def test_invalid_files_raise_clean_errors(tmp_path):
    with pytest.raises(SlideOpenError):
        open_slide(str(tmp_path / "nope.svs"))
    bad = tmp_path / "corrupt.svs"
    bad.write_bytes(os.urandom(4096))
    with pytest.raises(SlideOpenError):
        open_slide(str(bad))
    bad2 = tmp_path / "corrupt.tif"
    bad2.write_bytes(b"II*\x00" + os.urandom(2000))
    with pytest.raises(SlideOpenError):
        open_slide(str(bad2))
    other = tmp_path / "file.xyz"
    other.write_text("hello")
    with pytest.raises(SlideOpenError):
        open_slide(str(other))
    png = tmp_path / "trunc.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + os.urandom(100))
    with pytest.raises(SlideOpenError):
        open_slide(str(png))


# ----------------------------------------------------------------------------- MRXS diagnostics
SLIDEDAT = """[GENERAL]
SLIDE_VERSION = 01.02
SLIDE_NAME = test
OBJECTIVE_MAGNIFICATION = 20
[HIERARCHICAL]
INDEXFILE = Index.dat
[DATAFILE]
FILE_COUNT = 2
FILE_0 = Data0000.dat
FILE_1 = Data0001.dat
[LAYER_0_LEVEL_0_SECTION]
IMAGE_FORMAT = {fmt}
"""


def _make_mrxs(tmp_path, fmt="JPEG", files=("Index.dat", "Data0000.dat", "Data0001.dat"), slidedat=True):
    m = tmp_path / "slide.mrxs"
    m.write_text("[GENERAL]\n")
    d = tmp_path / "slide"
    d.mkdir()
    if slidedat:
        (d / "Slidedat.ini").write_text(SLIDEDAT.format(fmt=fmt))
    for f in files:
        (d / f).write_bytes(b"\0" * 16)
    return str(m)


def test_mrxs_missing_directory(tmp_path):
    m = tmp_path / "a.mrxs"
    m.write_text("x")
    rep = validate_mrxs(str(m))
    assert not rep.ok and "Companion data directory" in rep.errors[0]
    with pytest.raises(SlideOpenError) as e:
        open_slide(str(m))
    assert "Companion" in e.value.full_text()


def test_mrxs_missing_slidedat(tmp_path):
    rep = validate_mrxs(_make_mrxs(tmp_path, slidedat=False))
    assert not rep.ok and "Slidedat.ini" in rep.errors[0]


def test_mrxs_missing_data_file(tmp_path):
    rep = validate_mrxs(_make_mrxs(tmp_path, files=("Index.dat", "Data0000.dat")))
    assert any("data file(s) are missing" in e and "Data0001.dat" in e for e in rep.errors)


def test_mrxs_unsupported_compression(tmp_path):
    rep = validate_mrxs(_make_mrxs(tmp_path, fmt="JPEG2000"))
    assert any("Unsupported tile compression" in e for e in rep.errors)


def test_mrxs_valid_structure_corrupt_data(tmp_path):
    p = _make_mrxs(tmp_path)
    rep = validate_mrxs(p)
    assert rep.ok, rep.errors
    assert rep.info["Tile compression"] == "JPEG"
    with pytest.raises(SlideOpenError) as e:
        open_slide(p)  # structure valid but data are garbage -> clean error, no crash
    assert "structure looks valid" in e.value.full_text()


def test_mrxs_case_insensitive_lookup(tmp_path):
    p = _make_mrxs(tmp_path, files=("index.DAT", "data0000.dat", "DATA0001.DAT"))
    assert validate_mrxs(p).ok


def test_jpeg_bmp_and_icc(tmp_path, slides):
    from PIL import Image, ImageCms
    arr = slides["png_array"]
    Image.fromarray(arr).save(tmp_path / "a.bmp")
    r = open_slide(str(tmp_path / "a.bmp"))
    assert np.array_equal(r.read_region(0, 0, 0, 50, 40)[..., :3], arr[:40, :50])
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    Image.fromarray(arr).save(tmp_path / "a.jpg", quality=95, icc_profile=srgb)
    r = open_slide(str(tmp_path / "a.jpg"))
    assert r.icc_profile and r.level_count >= 2
    raw = r.read_region(0, 0, 0, 64, 64, colour_managed=False)
    cm = r.read_region(0, 0, 0, 64, 64, colour_managed=True)
    assert np.abs(raw.astype(int) - cm.astype(int)).max() <= 2     # sRGB -> sRGB is (near) identity
    assert np.abs(raw[..., :3].astype(int) - arr[:64, :64]).mean() < 4  # lossy JPEG close to source
