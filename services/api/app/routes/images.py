import asyncio
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from ..display import build_display_cog

from ..imaging import inspect_image
from ..repository import IMAGE_PROVENANCE_FIELDS
from ..schemas import ImageRegisterRequest, ImageResponse, ImageUpdateRequest

router = APIRouter(prefix="/images", tags=["images"])


def _proj4(crs: str | None) -> str | None:
    if not crs:
        return None
    from rasterio.crs import CRS

    try:
        return CRS.from_string(crs).to_proj4()
    except Exception:  # an unusual CRS must not break listing images
        return None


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
        proj4=_proj4(record.crs),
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


# one builder per image at a time; a second request waits for the first
_display_locks: dict[uuid.UUID, asyncio.Lock] = {}


@router.get("/{image_id}/display")
async def image_display(image_id: uuid.UUID, request: Request) -> FileResponse:
    """The image as a browser map can read it.

    GeoTIFF: a Cloud-Optimized GeoTIFF copy (8-bit RGB, same projection and
    pixel grid), built on first request and cached under data/display/.
    Supports HTTP Range requests, so the map fetches only what it shows.
    PNG: the file itself.
    """
    state = request.app.state
    image = await state.repo.get_image(image_id)
    if image is None:
        raise HTTPException(status_code=404, detail="image not found")
    if not Path(image.source_uri).is_file():
        raise HTTPException(status_code=404, detail=f"image file missing: {image.source_uri}")
    if image.kind == "png":
        return FileResponse(image.source_uri, media_type="image/png")

    path = state.settings.display_dir() / f"{image.image_id}.tif"
    lock = _display_locks.setdefault(image.image_id, asyncio.Lock())
    async with lock:
        if not path.is_file():
            await asyncio.to_thread(build_display_cog, image.source_uri, path)
    return FileResponse(path, media_type="image/tiff")
