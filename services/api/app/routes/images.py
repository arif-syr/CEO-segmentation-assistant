import asyncio
import uuid

from fastapi import APIRouter, HTTPException, Request

from ..imaging import inspect_image
from ..repository import IMAGE_PROVENANCE_FIELDS
from ..schemas import ImageRegisterRequest, ImageResponse, ImageUpdateRequest

router = APIRouter(prefix="/images", tags=["images"])


def _to_response(record) -> ImageResponse:
    return ImageResponse(
        image_id=record.image_id,
        source_uri=record.source_uri,
        kind=record.kind,
        crs=record.crs,
        width=record.width,
        height=record.height,
        checksum=record.checksum,
        provider=record.provider,
        acquired_at=record.acquired_at,
        license=record.license,
        source_ref=record.source_ref,
    )


@router.post("", response_model=ImageResponse, status_code=201)
async def register_image(body: ImageRegisterRequest, request: Request) -> ImageResponse:
    try:
        # file IO + checksum off the event loop
        provenance = {k: getattr(body, k) for k in IMAGE_PROVENANCE_FIELDS}
        record = await asyncio.to_thread(
            inspect_image, body.source_uri, body.kind, provenance
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    await request.app.state.repo.add_image(record)
    return _to_response(record)


@router.get("", response_model=list[ImageResponse])
async def list_images(request: Request) -> list[ImageResponse]:
    return [_to_response(r) for r in await request.app.state.repo.list_images()]


@router.get("/{image_id}", response_model=ImageResponse)
async def get_image(image_id: uuid.UUID, request: Request) -> ImageResponse:
    record = await request.app.state.repo.get_image(image_id)
    if record is None:
        raise HTTPException(status_code=404, detail="image not found")
    return _to_response(record)


@router.put("/{image_id}", response_model=ImageResponse)
async def update_image(
    image_id: uuid.UUID, body: ImageUpdateRequest, request: Request
) -> ImageResponse:
    """Set or correct provenance; fields left out are unchanged."""
    repo = request.app.state.repo
    if await repo.get_image(image_id) is None:
        raise HTTPException(status_code=404, detail="image not found")
    fields = body.model_dump(exclude_unset=True)
    record = await repo.update_image(image_id, fields)
    return _to_response(record)
