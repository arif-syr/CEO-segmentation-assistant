import time


def _wait_for_job(client, poll_url, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = client.get(poll_url).json()
        if body["status"] in ("succeeded", "failed"):
            return body
        time.sleep(0.02)
    raise AssertionError(f"job did not finish within {timeout}s: {body}")


def test_tiled_job_runs_async_and_succeeds(client, backend, geotiff_image):
    response = client.post(
        "/segment/tiled",
        json={"image_id": geotiff_image["image_id"], "text": "field"},
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["poll"] == f"/segment/jobs/{body['job_id']}"

    finished = _wait_for_job(client, body["poll"])
    assert finished["status"] == "succeeded"
    assert finished["result"]["mask_raster_uri"].endswith("masks.tif")
    assert finished["result"]["vector_uri"].endswith("masks.geojson")

    call = backend.tiled_calls[0]
    # defaults picked up from config/settings.yaml tunables
    assert call["tile_size"] == 1024
    assert call["overlap"] == 128
    assert call["text"] == "field"


def test_tiled_job_respects_explicit_tiling_params(client, backend, geotiff_image):
    response = client.post(
        "/segment/tiled",
        json={
            "image_id": geotiff_image["image_id"],
            "text": "field",
            "tile_size": 512,
            "overlap": 64,
        },
    )
    body = response.json()
    _wait_for_job(client, body["poll"])
    assert backend.tiled_calls[0]["tile_size"] == 512
    assert backend.tiled_calls[0]["overlap"] == 64


def test_tiled_job_failure_is_reported_not_fatal(client, backend, geotiff_image):
    backend.fail_tiled = RuntimeError("GPU exploded")
    response = client.post(
        "/segment/tiled",
        json={"image_id": geotiff_image["image_id"], "text": "field"},
    )
    finished = _wait_for_job(client, response.json()["poll"])
    assert finished["status"] == "failed"
    assert "GPU exploded" in finished["error"]
    # the app is still alive and serving
    assert client.get("/healthz").status_code == 200


def test_unknown_image_404(client, missing_uuid):
    response = client.post(
        "/segment/tiled", json={"image_id": missing_uuid, "text": "field"}
    )
    assert response.status_code == 404


def test_unknown_job_404(client, missing_uuid):
    assert client.get(f"/segment/jobs/{missing_uuid}").status_code == 404
