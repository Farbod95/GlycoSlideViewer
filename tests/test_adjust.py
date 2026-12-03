"""Non-destructive display adjustments, presets and comparison."""
import numpy as np
import pytest

from glycoslide.render.adjust import PRESETS, RANGES, Adjustments, preset


def test_neutral_is_identity_and_inactive():
    a = Adjustments()
    assert a.is_neutral() and not a.active
    x = np.random.default_rng(0).integers(0, 256, (40, 50, 4), dtype=np.uint8)
    assert a.apply(x) is x
    assert np.array_equal(a.lut(), np.repeat(np.arange(256, dtype=np.uint8)[:, None], 3, 1))


def test_lut_matches_formula():
    a = Adjustments(brightness=0.05, contrast=1.3, gamma=0.8, exposure=0.5, red=1.1, green=0.95, blue=0.9)
    x = np.arange(256) / 255.0
    for c, gain in enumerate((1.1, 0.95, 0.9)):
        y = (x * gain * 2 ** 0.5 - 0.5) * 1.3 + 0.5 + 0.05
        y = np.clip(y, 0, 1) ** (1 / 0.8)
        assert np.abs(a.lut()[:, c].astype(int) - np.round(y * 255)).max() <= 1


def test_saturation_and_alpha():
    px = np.array([[[200, 100, 50, 255], [10, 20, 30, 0]]], np.uint8)
    grey = Adjustments(saturation=0.0).apply(px)
    assert grey[0, 0, 0] == grey[0, 0, 1] == grey[0, 0, 2]
    assert list(grey[..., 3].ravel()) == [255, 0]
    more = Adjustments(saturation=2.0).apply(px)
    assert more[0, 0, 0] > 200 and more[0, 0, 2] < 50          # chroma increased
    assert np.array_equal(px, np.array([[[200, 100, 50, 255], [10, 20, 30, 0]]], np.uint8))  # input untouched


def test_weak_stain_preset_increases_stain_contrast():
    # pale pink stain on near-white background
    bg = np.array([[[240, 238, 242, 255]]], np.uint8)
    stain = np.array([[[225, 205, 215, 255]]], np.uint8)
    a = preset("Weak stain")
    assert a.active and "Weak stain" in PRESETS

    def dist(u, v):
        return np.linalg.norm(u[0, 0, :3].astype(float) - v[0, 0, :3].astype(float))
    assert dist(a.apply(stain), a.apply(bg)) > 1.6 * dist(stain, bg)
    assert a.apply(bg)[0, 0, :3].max() < 255          # background not clipped to pure white
    assert dist(preset("Weak stain (strong)").apply(stain), preset("Weak stain (strong)").apply(bg)) > \
        dist(a.apply(stain), a.apply(bg))


def test_serialisation_and_clamping():
    a = Adjustments(contrast=1.5, saturation=0.3, enabled=False)
    b = Adjustments.from_dict(a.to_dict())
    assert b == a and not b.active
    c = Adjustments.from_dict({"gamma": 99, "brightness": -9, "unknown": 1})
    assert c.gamma == RANGES["gamma"][1] and c.brightness == RANGES["brightness"][0]
    assert "contrast 1.5" in a.describe() or a.describe().startswith("none")


def test_exports_original_by_default_and_adjusted_on_request(slides, doc, tmp_path):
    import json
    from PIL import Image
    from glycoslide.export.exporter import CoreExportOptions, RegionExportOptions, export_cores, export_region
    from glycoslide.tma.model import Core
    from synthetic import render
    doc.adjustments = preset("Weak stain")
    k = Core(cx=4000, cy=3000, rx=300, ry=300, label="K")
    doc.tma.loose_cores.append(k)
    src = None
    for adjusted, sub in ((False, "orig"), (True, "adj")):
        meta = export_cores(doc, [k], str(tmp_path / sub), CoreExportOptions(fmt="png", adjusted=adjusted))
        rec = meta["cores"][0]
        img = np.asarray(Image.open(tmp_path / sub / rec["file"]))
        x0, y0 = map(int, rec["source_box_level0"][:2])
        src = render(x0, y0, img.shape[1], img.shape[0], 1, 8000, 6000, slides["cores"][0])
        m = img[..., 3] == 255
        if not adjusted:
            assert np.array_equal(img[m][:, :3], src[m]) and rec["display_adjustments"].startswith("none")
        else:
            exp = doc.adjustments.apply(np.dstack([src, np.full(src.shape[:2], 255, np.uint8)]))[..., :3]
            assert np.array_equal(img[m][:, :3], exp[m])
            assert rec["display_adjustments"]["contrast"] == 1.8
    p = str(tmp_path / "r.tif")
    meta = export_region(doc, (1000, 1000, 1600, 1400), p, RegionExportOptions(fmt="tiff", adjusted=True))
    import tifffile
    a = tifffile.imread(p)
    ref = render(1000, 1000, 600, 400, 1, 8000, 6000, slides["cores"][0])
    assert np.array_equal(a, doc.adjustments.apply(ref))
    assert json.load(open(p + ".json"))["display_adjustments"]["saturation"] == 1.6


def test_adjustments_saved_in_project(doc):
    from glycoslide.project.document import SlideDocument
    doc.adjustments = Adjustments(contrast=1.4, red=1.1, enabled=False)
    d2 = SlideDocument(doc.reader)
    d2.load_dict(doc.to_dict())
    assert d2.adjustments == doc.adjustments


def test_panel_controls(qapp, doc):
    from glycoslide.render.cache import TileCache
    from glycoslide.render.viewer import SlideViewer
    from glycoslide.ui.adjust_panel import AdjustPanel

    class S(dict):
        def get(self, k, d=None):
            return super().get(k, d)
    v = SlideViewer(doc, TileCache(), S())
    main = type("M", (), {"viewers": lambda self: [v]})()
    p = AdjustPanel(main)
    p.set_viewer(v)
    sl, sp = p.rows["contrast"]
    sl.setValue(150)                       # slider step 0.01 -> 1.5
    assert doc.adjustments.contrast == pytest.approx(1.5) and sp.value() == pytest.approx(1.5)
    sp.setValue(0.9)
    assert doc.adjustments.contrast == pytest.approx(0.9)
    p.apply_preset("Weak stain")
    assert doc.adjustments.gamma == 0.8 and p.rows["gamma"][1].value() == pytest.approx(0.8)
    p.enable.setChecked(False)
    assert not doc.adjustments.active and doc.adjustments.gamma == 0.8
    p.reset_all()
    assert doc.adjustments.is_neutral()
    for b in p.cmp_group.buttons():
        if b.property("mode") == "split":
            b.setChecked(True)
    assert v.compare_mode == "split"
    v.shutdown()
