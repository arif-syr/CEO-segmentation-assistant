"""Draw returned polygons (and clicked points) over the displayed image.

The API returns polygons in the image's CRS when the image is georeferenced
(`polygon.properties.coord_space == "crs"`) and in pixel coordinates
otherwise. The display works in pixels, so CRS rings go through the raster's
inverse affine transform first — the same honesty rule as everywhere else:
`coord_space` decides, nothing is assumed.
"""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np

# distinguishable overlay colors, cycled per polygon
_COLORS = [
    (255, 64, 64),
    (64, 160, 255),
    (64, 220, 120),
    (255, 190, 40),
    (200, 90, 255),
    (0, 210, 210),
]


def geometry_to_pixel_rings(
    geometry: dict[str, Any],
    coord_space: str,
    source_uri: str | None = None,
) -> list[list[tuple[float, float]]]:
    """GeoJSON (Multi)Polygon → list of exterior rings in pixel coordinates.

    coord_space is the `polygon.properties.coord_space` value from the API:
    "pixel" passes through, "crs" is converted via the raster's inverse
    affine transform.
    """
    if geometry["type"] == "Polygon":
        polygons = [geometry["coordinates"]]
    elif geometry["type"] == "MultiPolygon":
        polygons = geometry["coordinates"]
    else:
        raise ValueError(f"cannot draw geometry type {geometry['type']!r}")

    if coord_space == "crs":
        import rasterio

        with rasterio.open(source_uri) as src:
            inverse = ~src.transform

        def to_pixel(x: float, y: float) -> tuple[float, float]:
            col, row = inverse * (x, y)
            return float(col), float(row)
    elif coord_space == "pixel":
        def to_pixel(x: float, y: float) -> tuple[float, float]:
            return float(x), float(y)
    else:
        raise ValueError(f"unknown coord_space {coord_space!r}")

    return [[to_pixel(x, y) for x, y in polygon[0]] for polygon in polygons]


def draw_polygons(
    base_rgb: np.ndarray,
    pixel_rings_per_feature: Sequence[list[list[tuple[float, float]]]],
    points: Sequence[tuple[float, float, int]] = (),
) -> np.ndarray:
    """Overlay outlines + translucent fill for each feature, plus click
    markers (green = foreground, red = background). Pure PIL/numpy."""
    from PIL import Image, ImageDraw

    image = Image.fromarray(base_rgb).convert("RGBA")
    fill_layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(fill_layer)

    for feature_index, rings in enumerate(pixel_rings_per_feature):
        color = _COLORS[feature_index % len(_COLORS)]
        for ring in rings:
            if len(ring) < 3:
                continue
            draw.polygon(ring, fill=color + (70,), outline=color + (255,), width=3)

    image = Image.alpha_composite(image, fill_layer)
    draw = ImageDraw.Draw(image)
    radius = max(3, min(image.size) // 150)
    for x, y, label in points:
        color = (0, 230, 0, 255) if label == 1 else (230, 0, 0, 255)
        draw.ellipse(
            (x - radius, y - radius, x + radius, y + radius),
            fill=color, outline=(255, 255, 255, 255), width=2,
        )
    return np.asarray(image.convert("RGB"))
