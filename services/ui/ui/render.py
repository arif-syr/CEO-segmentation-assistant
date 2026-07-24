"""Load an image file into displayable RGB pixels.

The UI container mounts the same /data volume as the API, so `source_uri`
paths stored in the database resolve here too. GeoTIFFs (often 16-bit,
multi-band) are stretched to 8-bit RGB for display; PNGs load directly.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


def render_to_rgb(source_uri: str) -> np.ndarray:
    """File → HxWx3 uint8 array for gr.Image."""
    path = Path(source_uri)
    if not path.is_file():
        raise FileNotFoundError(f"image not found (is /data mounted?): {source_uri}")
    if path.suffix.lower() in (".tif", ".tiff", ".gtiff"):
        return _render_geotiff(path)
    from PIL import Image

    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"))


def _render_geotiff(path: Path) -> np.ndarray:
    import rasterio

    with rasterio.open(path) as src:
        count = min(3, src.count)
        bands = src.read(indexes=list(range(1, count + 1))).astype("float32")

    stretched = []
    for band in bands:
        # 2–98 percentile stretch: robust to a few extreme pixels, which a
        # plain min-max stretch would let wash out the whole display
        lo, hi = np.percentile(band, (2, 98))
        if hi <= lo:
            lo, hi = float(band.min()), float(band.max() or 1.0)
        scaled = np.clip((band - lo) / (hi - lo) if hi > lo else band * 0.0, 0.0, 1.0)
        stretched.append((scaled * 255.0).astype(np.uint8))

    array = np.stack(stretched, axis=-1)
    if array.shape[-1] == 1:
        array = np.repeat(array, 3, axis=-1)
    return array
