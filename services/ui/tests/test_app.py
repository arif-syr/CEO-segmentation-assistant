"""App-level tests: pure helpers plus a smoke test that the Blocks graph
builds. No server is launched and no API is contacted."""

import httpx
import pytest

from ui.app import annotation_rows, choice_to_image_id, create_ui, image_choice
from ui.client import ApiClient


def test_image_choice_roundtrip():
    image = {
        "image_id": "3f8b0a52-0000-0000-0000-000000000001",
        "source_uri": "/data/scene.tif",
        "crs": "EPSG:32633",
    }
    choice = image_choice(image)
    assert "scene.tif" in choice
    assert "EPSG:32633" in choice
    assert choice_to_image_id(choice) == image["image_id"]


def test_image_choice_marks_pixel_space_images():
    image = {"image_id": "id-1", "source_uri": "/data/photo.png", "crs": None}
    assert "pixel-space" in image_choice(image)


def test_annotation_rows_shape():
    rows = annotation_rows([
        {
            "annotation_id": "a1", "label": "field", "status": "accepted",
            "source": "model", "split": "train", "score": 0.87654,
        },
        {
            "annotation_id": "a2", "label": "forest", "status": "proposed",
            "source": "human_new", "split": "unassigned", "score": None,
        },
    ])
    assert rows == [
        ["a1", "field", "accepted", "model", "train", 0.877],
        ["a2", "forest", "proposed", "human_new", "unassigned", None],
    ]


def test_blocks_graph_builds():
    pytest.importorskip("gradio")

    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"UI build must not call the API ({request.url})")

    client = ApiClient("http://api.test", transport=httpx.MockTransport(refuse))
    demo = create_ui(client)
    # the Blocks graph exists and contains our labeled components
    component_labels = {
        getattr(block, "label", None) for block in demo.blocks.values()
    }
    assert "API status" in component_labels
    assert "Image (click to segment)" in component_labels
