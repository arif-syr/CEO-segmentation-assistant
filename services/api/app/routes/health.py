from fastapi import APIRouter, Request

from ..schemas import HealthResponse

router = APIRouter()


@router.get("/healthz", response_model=HealthResponse)
async def healthz(request: Request) -> HealthResponse:
    ready = request.app.state.backend.loaded
    return HealthResponse(status="ready" if ready else "loading")
