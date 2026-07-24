import uuid

import pytest


def test_text_prompt_returns_and_persists_all_instances(client, repo, backend, geotiff_image):
    response = client.post(
        "/segment/concept",
        json={"image_id": geotiff_image["image_id"], "text": "agricultural field"},
    )
    assert response.status_code == 200, response.text
    instances = response.json()["instances"]
    assert len(instances) == 2
    assert backend.concept_calls == [
        {"image_id": uuid.UUID(geotiff_image["image_id"]), "text": "agricultural field"}
    ]

    for instance in instances:
        assert instance["label"] == "agricultural field"
        stored = repo.annotations[uuid.UUID(instance["annotation_id"])]
        assert stored.source == "model"
        assert stored.status == "proposed"
        assert stored.prompt == {
            "type": "text",
            "value": "agricultural field",
            "backend": "samgeo",
            "model": "facebook/sam3",
        }
    # scores come through per instance
    assert [i["score"] for i in instances] == pytest.approx([0.8, 0.7])


def test_exemplars_get_explicit_not_supported_error(client, repo, backend, geotiff_image):
    response = client.post(
        "/segment/concept",
        json={
            "image_id": geotiff_image["image_id"],
            "text": "field",
            "exemplars": [{"box": [10, 10, 120, 120]}],
        },
    )
    assert response.status_code == 501
    assert "not yet supported" in response.json()["detail"]
    # nothing ran, nothing was persisted
    assert backend.concept_calls == []
    assert repo.annotations == {}


def test_neither_text_nor_exemplars_rejected(client, geotiff_image):
    response = client.post(
        "/segment/concept", json={"image_id": geotiff_image["image_id"]}
    )
    assert response.status_code == 422


def test_unknown_image_404(client, missing_uuid):
    response = client.post(
        "/segment/concept", json={"image_id": missing_uuid, "text": "field"}
    )
    assert response.status_code == 404
