"""App-level tests: pure helpers plus a smoke test that the Blocks graph
builds. No server is launched and no API is contacted."""

import httpx
import pytest

from ui.app import (
    annotation_rows,
    choice_to_image_id,
    create_ui,
    discover_unregistered,
    image_choice,
    sync_images,
    tiled_readiness,
)
from ui.client import ApiClient


def geotiff(source_uri="/data/images/scene.tif"):
    return {
        "image_id": "id-tif", "source_uri": source_uri, "kind": "geotiff",
        "crs": "EPSG:3857", "width": 1734, "height": 1743,
    }


def png(source_uri="/data/images/photo.png"):
    return {
        "image_id": "id-png", "source_uri": source_uri, "kind": "png",
        "crs": None, "width": 100, "height": 200,
    }


# ---------------------------------------------------------------------------
# tiled readiness — the guard that stops silent PNG sweeps
# ---------------------------------------------------------------------------

def test_geotiff_is_sweepable_and_says_so():
    ready, note = tiled_readiness(geotiff())
    assert ready is True
    assert "scene.tif" in note
    assert "EPSG:3857" in note
    assert "1734×1743" in note


def test_png_is_refused_with_an_explanation():
    ready, note = tiled_readiness(png())
    assert ready is False
    assert "photo.png" in note
    assert "PNG" in note
    # explains *why*, and points at the thing that does work
    assert "GeoTIFF" in note
    assert "Segment tab" in note


# ---------------------------------------------------------------------------
# image folder discovery
# ---------------------------------------------------------------------------

class FakeClient:
    def __init__(self, existing=()):
        self._images = list(existing)
        self.registered: list[str] = []

    def list_images(self):
        return list(self._images)

    def register_image(self, source_uri, kind=None):
        self.registered.append(source_uri)
        record = {
            "image_id": f"id-{len(self._images)}", "source_uri": source_uri,
            "kind": "geotiff" if source_uri.endswith(".tif") else "png",
            "crs": None, "width": 1, "height": 1,
        }
        self._images.append(record)
        return record


def test_discovers_only_new_supported_files(tmp_path):
    (tmp_path / "a.tif").write_bytes(b"x")
    (tmp_path / "b.png").write_bytes(b"x")
    (tmp_path / "known.png").write_bytes(b"x")
    (tmp_path / "photo.jpeg").write_bytes(b"x")   # unsupported by the schema
    (tmp_path / "notes.txt").write_bytes(b"x")    # not an image at all
    (tmp_path / "subdir").mkdir()

    client = FakeClient(existing=[png(str(tmp_path / "known.png"))])
    to_register, skipped = discover_unregistered(client, tmp_path)

    assert [p.name for p in to_register] == ["a.tif", "b.png"]
    assert [p.name for p in skipped] == ["photo.jpeg"]


def test_sync_registers_new_files_and_reports_skipped(tmp_path):
    (tmp_path / "scene.tif").write_bytes(b"x")
    (tmp_path / "photo.jpeg").write_bytes(b"x")
    client = FakeClient()

    images, note = sync_images(client, tmp_path)

    assert client.registered == [str(tmp_path / "scene.tif")]
    assert len(images) == 1
    assert "registered 1 new image" in note
    assert "photo.jpeg" in note and "skipped" in note


def test_sync_is_idempotent(tmp_path):
    (tmp_path / "scene.tif").write_bytes(b"x")
    client = FakeClient()
    sync_images(client, tmp_path)
    sync_images(client, tmp_path)
    assert len(client.registered) == 1  # not re-registered on the second pass


def test_sync_survives_a_registration_failure(tmp_path):
    (tmp_path / "bad.tif").write_bytes(b"x")

    class FailingClient(FakeClient):
        def register_image(self, source_uri, kind=None):
            from ui.client import ApiError

            raise ApiError(422, "not a valid GeoTIFF")

    client = FailingClient()
    images, note = sync_images(client, tmp_path)
    assert images == []
    assert "failed" in note and "not a valid GeoTIFF" in note


def test_missing_directory_is_not_an_error(tmp_path):
    client = FakeClient()
    assert discover_unregistered(client, tmp_path / "nope") == ([], [])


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
