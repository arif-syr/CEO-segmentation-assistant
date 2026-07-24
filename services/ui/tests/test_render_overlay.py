import numpy as np
import pytest

from ui.overlay import draw_polygons, geometry_to_pixel_rings
from ui.render import render_to_rgb


def test_render_png(png_path):
    rgb = render_to_rgb(str(png_path))
    assert rgb.shape == (30, 40, 3)
    assert rgb.dtype == np.uint8


def test_render_geotiff_stretches_to_uint8(geotiff_path):
    rgb = render_to_rgb(str(geotiff_path))
    assert rgb.shape == (64, 64, 3)
    assert rgb.dtype == np.uint8
    # a 0..4000 uint16 source must actually use the display range
    assert rgb.max() > 200


def test_render_missing_file():
    with pytest.raises(FileNotFoundError):
        render_to_rgb("/nope/missing.tif")


def test_rings_pixel_passthrough():
    geometry = {
        "type": "MultiPolygon",
        "coordinates": [[[[1, 2], [11, 2], [11, 12], [1, 12], [1, 2]]]],
    }
    (ring,) = geometry_to_pixel_rings(geometry, coord_space="pixel")
    assert ring[0] == (1.0, 2.0)
    assert ring[2] == (11.0, 12.0)


def test_rings_crs_converted_via_inverse_transform(geotiff_path):
    # CRS x 500100..500200 → cols 10..20; CRS y 4649576..4649676 → rows 10..20
    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [500100, 4649676], [500200, 4649676], [500200, 4649576],
            [500100, 4649576], [500100, 4649676],
        ]],
    }
    (ring,) = geometry_to_pixel_rings(
        geometry, coord_space="crs", source_uri=str(geotiff_path)
    )
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    assert (min(xs), max(xs)) == (pytest.approx(10.0), pytest.approx(20.0))
    assert (min(ys), max(ys)) == (pytest.approx(10.0), pytest.approx(20.0))


def test_rings_unknown_coord_space_rejected():
    with pytest.raises(ValueError, match="coord_space"):
        geometry_to_pixel_rings(
            {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
            coord_space="lonlat?",
        )


def test_draw_polygons_changes_pixels_and_keeps_base_intact():
    base = np.zeros((50, 50, 3), dtype=np.uint8)
    rings = [[[(5, 5), (30, 5), (30, 30), (5, 30), (5, 5)]]]
    out = draw_polygons(base, rings, points=[(10, 10, 1), (20, 20, 0)])
    assert out.shape == base.shape
    assert out.dtype == np.uint8
    assert out.sum() > 0          # something was drawn
    assert base.sum() == 0        # input not mutated
