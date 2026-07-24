"""Geometry helpers: binary masks → GeoJSON, honest about coordinate space.

For GeoTIFFs the mask is vectorized through the raster's affine transform so
polygon coordinates are real-world (image CRS). For PNGs there is no
transform and no CRS — coordinates stay in pixels and nothing here invents
georeferencing.
"""

from __future__ import annotations

from typing import Any

import numpy as np


def mask_to_geojson(
    mask: np.ndarray,
    transform=None,
    simplify_tolerance: float | None = None,
) -> dict[str, Any] | None:
    """Vectorize a binary HxW mask into a GeoJSON MultiPolygon.

    Args:
        mask: boolean or 0/1 array.
        transform: rasterio Affine mapping pixel→CRS coordinates. None means
            pixel space (identity transform).
        simplify_tolerance: optional Douglas-Peucker tolerance in output units.

    Returns None if the mask is empty.
    """
    from rasterio import features
    from rasterio.transform import Affine
    from shapely.geometry import MultiPolygon, mapping, shape
    from shapely.ops import unary_union

    mask = np.asarray(mask)
    if mask.dtype != np.uint8:
        mask = (mask > 0).astype(np.uint8)
    if not mask.any():
        return None

    if transform is None:
        transform = Affine.identity()

    polygons = [
        shape(geom)
        for geom, value in features.shapes(mask, mask=mask.astype(bool), transform=transform)
        if value == 1
    ]
    if not polygons:
        return None

    merged = unary_union(polygons)
    if simplify_tolerance:
        merged = merged.simplify(simplify_tolerance, preserve_topology=True)
    if merged.is_empty:
        return None
    if merged.geom_type == "Polygon":
        merged = MultiPolygon([merged])
    elif merged.geom_type != "MultiPolygon":
        # unary_union of polygons can only yield (Multi)Polygon, but guard anyway
        merged = MultiPolygon([g for g in merged.geoms if g.geom_type == "Polygon"])
    return mapping(merged)


def read_raster_transform(source_uri: str):
    """Affine transform of a GeoTIFF, or None if it has none (identity)."""
    import rasterio
    from rasterio.transform import Affine

    with rasterio.open(source_uri) as src:
        if src.transform == Affine.identity():
            return None
        return src.transform
