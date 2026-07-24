import asyncio
import uuid

from fastapi import APIRouter, HTTPException, Request

from ..imaging import inspect_image
from ..schemas import ImageRegisterRequest, ImageResponse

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
    )


@router.post("", response_model=ImageResponse, status_code=201)
async def register_image(body: ImageRegisterRequest, request: Request) -> ImageResponse:
    try:
        # file IO + checksum off the event loop
        record = await asyncio.to_thread(inspect_image, body.source_uri, body.kind)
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
