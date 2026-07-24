from __future__ import annotations

import numpy as np
import pytest


@pytest.fixture
def geotiff_path(tmp_path):
    """64x64 GeoTIFF, uint16, same layout as the api test fixture:
    origin (500000, 4649776), 10 m pixels, EPSG:32633."""
    import rasterio
    from rasterio.transform import from_origin

    path = tmp_path / "scene.tif"
    data = np.random.default_rng(0).integers(0, 4000, (3, 64, 64), dtype=np.uint16)
    with rasterio.open(
        path, "w", driver="GTiff", height=64, width=64, count=3, dtype="uint16",
        crs="EPSG:32633", transform=from_origin(500000, 4649776, 10, 10),
    ) as dst:
        dst.write(data)
    return path


@pytest.fixture
def png_path(tmp_path):
    from PIL import Image

    path = tmp_path / "photo.png"
    Image.new("RGB", (40, 30), color=(10, 60, 10)).save(path)
    return path
