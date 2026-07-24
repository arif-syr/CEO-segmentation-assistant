"""ApiClient tests against httpx.MockTransport — no server, no network."""

import json

import httpx
import pytest

from ui.client import ApiClient, ApiError


def make_client(handler) -> ApiClient:
    return ApiClient("http://api.test", transport=httpx.MockTransport(handler))


def test_interactive_payload_shape():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"annotation_id": "a", "polygon": {}})

    client = make_client(handler)
    client.segment_interactive(
        image_id="img-1",
        points=[{"x": 1, "y": 2, "label": 1}],
        prior_annotation_id="prev-1",
        label="field",
    )
    assert seen["path"] == "/segment/interactive"
    assert seen["body"] == {
        "image_id": "img-1",
        "points": [{"x": 1, "y": 2, "label": 1}],
        "label": "field",
        "prior_annotation_id": "prev-1",
    }


def test_concept_exemplars_are_annotation_refs():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"instances": []})

    make_client(handler).segment_concept(
        image_id="img-1", text=None, exemplar_annotation_ids=["ann-1", "ann-2"]
    )
    assert seen["body"] == {
        "image_id": "img-1",
        "exemplars": [{"annotation_id": "ann-1"}, {"annotation_id": "ann-2"}],
    }


def test_error_detail_is_surfaced():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"detail": "image is not georeferenced"})

    with pytest.raises(ApiError) as excinfo:
        make_client(handler).segment_interactive("img-1", points=[])
    assert excinfo.value.status_code == 422
    assert "not georeferenced" in excinfo.value.detail


def test_annotation_update_uses_put():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={})

    make_client(handler).update_annotation("ann-9", status="accepted", label="field")
    assert seen["method"] == "PUT"
    assert seen["path"] == "/annotations/ann-9"
    assert seen["body"] == {"status": "accepted", "label": "field"}


def test_list_annotations_query_params():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json=[])

    make_client(handler).list_annotations(image_id="img-1", status="accepted")
    assert seen["params"] == {"image_id": "img-1", "status": "accepted"}
