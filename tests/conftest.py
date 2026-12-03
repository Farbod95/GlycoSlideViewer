import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from synthetic import tma_layout, write_pyramid  # noqa: E402

W, H = 8000, 6000


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication
    QCoreApplication.setOrganizationName("GlycoSlideTest")
    QCoreApplication.setApplicationName("GlycoSlideTest")
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(scope="session")
def slides(tmp_path_factory):
    d = tmp_path_factory.mktemp("slides")
    out = {}
    out["generic"] = str(d / "generic.tif")
    write_pyramid(out["generic"], W, H, compression="zlib")
    out["ome"] = str(d / "pyr.ome.tif")
    write_pyramid(out["ome"], W, H, compression="zlib", subifds=True, ome=True)
    out["jpeg"] = str(d / "jpeg.tif")
    write_pyramid(out["jpeg"], W, H, compression="jpeg")
    # single-level striped TIFF (non pyramidal)
    import numpy as np
    import tifffile
    from synthetic import render
    cores, _, _ = tma_layout(3000, 2000)
    img = render(0, 0, 3000, 2000, 1, 3000, 2000, cores)
    out["flat"] = str(d / "flat.tiff")
    tifffile.imwrite(out["flat"], img, photometric="rgb", compression="zlib")
    from PIL import Image
    out["png"] = str(d / "small.png")
    Image.fromarray(img[:900, :1200]).save(out["png"])
    out["png_array"] = img[:900, :1200]
    out["flat_array"] = img
    out["cores"] = tma_layout(W, H)
    out["dir"] = str(d)
    return out


@pytest.fixture()
def doc(slides, qapp):
    from glycoslide.io.factory import open_slide
    from glycoslide.project.document import SlideDocument
    r = open_slide(slides["generic"])
    d = SlideDocument(r)
    d.thumbnail = r.thumbnail(1024)
    yield d
    r.close()


def settle(app, viewer, timeout=10.0):
    import time
    t0 = time.time()
    viewer.viewport().repaint()
    while time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.01)
        if viewer.loader.pending == 0:
            viewer.viewport().repaint()
            app.processEvents()
            if viewer.loader.pending == 0:
                return
    raise TimeoutError("tiles did not finish loading")
