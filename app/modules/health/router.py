from fastapi import APIRouter

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", summary="Process liveness")
async def live() -> dict[str, str]:
    """Report that the HTTP process is responding."""
    return {"status": "ok"}


@router.get("/ready", summary="Service readiness")
async def ready() -> dict[str, str]:
    """Report readiness; no external dependencies exist in this delivery."""
    return {"status": "ready"}
