"""Annotation review endpoints — where the data flywheel actually turns.

Accepting, relabeling, re-drawing, or split-assigning writes straight to the
annotations table; that table is the entire fine-tuning dataset later. A
geometry edit flips source to 'human_correction' so corrections are
distinguishable from raw model output.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, Request

from ..repository import AnnotationRecord, as_multipolygon
from ..schemas import AnnotationCreateRequest, AnnotationResponse, AnnotationUpdateRequest

router = APIRouter(prefix="/annotations", tags=["annotations"])


def _to_response(record: AnnotationRecord) -> AnnotationResponse:
    return AnnotationResponse(
        annotation_id=record.annotation_id,
        image_id=record.image_id,
        geometry=record.geometry,
        label=record.label,
        source=record.source,
        prompt=record.prompt,
        score=record.score,
        status=record.status,
        split=record.split,
        created_by=record.created_by,
    )


@router.get("", response_model=list[AnnotationResponse])
async def list_annotations(
    request: Request,
    image_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, pattern="^(proposed|accepted|rejected)$"),
) -> list[AnnotationResponse]:
    records = await request.app.state.repo.list_annotations(image_id=image_id, status=status)
    return [_to_response(r) for r in records]


@router.get("/{annotation_id}", response_model=AnnotationResponse)
async def get_annotation(annotation_id: uuid.UUID, request: Request) -> AnnotationResponse:
    record = await request.app.state.repo.get_annotation(annotation_id)
    if record is None:
        raise HTTPException(status_code=404, detail="annotation not found")
    return _to_response(record)


@router.post("", response_model=AnnotationResponse, status_code=201)
async def create_annotation(
    body: AnnotationCreateRequest, request: Request
) -> AnnotationResponse:
    """Register a fully human-drawn annotation (source='human_new')."""
    repo = request.app.state.repo
    if await repo.get_image(body.image_id) is None:
        raise HTTPException(status_code=404, detail="image not found")
    try:
        geometry = as_multipolygon(body.geometry)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    record = AnnotationRecord(
        annotation_id=uuid.uuid4(),
        image_id=body.image_id,
        geometry=geometry,
        label=body.label,
        source="human_new",
        prompt=None,
        score=None,
        status="accepted",  # a human drew it; it is by definition accepted
        split=body.split,
        created_by=body.created_by,
    )
    await repo.add_annotation(record)
    return _to_response(record)


@router.put("/{annotation_id}", response_model=AnnotationResponse)
async def update_annotation(
    annotation_id: uuid.UUID, body: AnnotationUpdateRequest, request: Request
) -> AnnotationResponse:
    repo = request.app.state.repo
    existing = await repo.get_annotation(annotation_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="annotation not found")

    fields: dict = {}
    if body.label is not None:
        fields["label"] = body.label
    if body.status is not None:
        fields["status"] = body.status
    if body.split is not None:
        fields["split"] = body.split
    if body.created_by is not None:
        fields["created_by"] = body.created_by
    if body.geometry is not None:
        try:
            fields["geometry"] = as_multipolygon(body.geometry)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        # an edited shape is human ground truth, not model output
        if existing.source == "model":
            fields["source"] = "human_correction"
    if not fields:
        return _to_response(existing)

    updated = await repo.update_annotation(annotation_id, fields)
    return _to_response(updated)
