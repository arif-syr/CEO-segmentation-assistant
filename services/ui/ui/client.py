"""Thin HTTP client for the segmentation API.

The UI never touches the database or the model directly — everything goes
through these endpoints (BUILD_PROMPT.md §4c). Kept gradio-free so it can be
tested with httpx.MockTransport and reused by any other client.
"""

from __future__ import annotations

from typing import Any

import httpx


class ApiError(RuntimeError):
    """An API call failed; carries the server's `detail` message when present."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(f"API error {status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail


class ApiClient:
    def __init__(self, base_url: str, transport: httpx.BaseTransport | None = None,
                 timeout: float = 300.0):
        # long default timeout: interactive SAM-3 calls on a cold GPU are slow
        self._client = httpx.Client(
            base_url=base_url, transport=transport, timeout=timeout
        )

    def _request(self, method: str, path: str, **kwargs) -> Any:
        response = self._client.request(method, path, **kwargs)
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except Exception:
                detail = response.text
            raise ApiError(response.status_code, str(detail))
        return response.json()

    # -- health ------------------------------------------------------------

    def healthz(self) -> dict:
        return self._request("GET", "/healthz")

    # -- images ------------------------------------------------------------

    def register_image(self, source_uri: str, kind: str | None = None) -> dict:
        payload: dict[str, Any] = {"source_uri": source_uri}
        if kind:
            payload["kind"] = kind
        return self._request("POST", "/images", json=payload)

    def list_images(self) -> list[dict]:
        return self._request("GET", "/images")

    def get_image(self, image_id: str) -> dict:
        return self._request("GET", f"/images/{image_id}")

    # -- segmentation ------------------------------------------------------

    def segment_interactive(
        self,
        image_id: str,
        points: list[dict],
        box: list[float] | None = None,
        prior_annotation_id: str | None = None,
        label: str = "unlabeled",
    ) -> dict:
        payload: dict[str, Any] = {
            "image_id": image_id,
            "points": points,
            "label": label,
        }
        if box is not None:
            payload["box"] = box
        if prior_annotation_id:
            payload["prior_annotation_id"] = prior_annotation_id
        return self._request("POST", "/segment/interactive", json=payload)

    def segment_concept(
        self,
        image_id: str,
        text: str | None = None,
        exemplar_annotation_ids: list[str] | None = None,
    ) -> dict:
        payload: dict[str, Any] = {"image_id": image_id}
        if text:
            payload["text"] = text
        if exemplar_annotation_ids:
            payload["exemplars"] = [
                {"annotation_id": annotation_id}
                for annotation_id in exemplar_annotation_ids
            ]
        return self._request("POST", "/segment/concept", json=payload)

    def segment_tiled(self, image_id: str, text: str,
                      tile_size: int | None = None, overlap: int | None = None) -> dict:
        payload: dict[str, Any] = {"image_id": image_id, "text": text}
        if tile_size:
            payload["tile_size"] = tile_size
        if overlap is not None:
            payload["overlap"] = overlap
        return self._request("POST", "/segment/tiled", json=payload)

    def get_job(self, job_id: str) -> dict:
        return self._request("GET", f"/segment/jobs/{job_id}")

    # -- annotations -------------------------------------------------------

    def list_annotations(self, image_id: str | None = None, status: str | None = None) -> list[dict]:
        params: dict[str, str] = {}
        if image_id:
            params["image_id"] = image_id
        if status:
            params["status"] = status
        return self._request("GET", "/annotations", params=params)

    def update_annotation(self, annotation_id: str, **fields) -> dict:
        return self._request("PUT", f"/annotations/{annotation_id}", json=fields)
