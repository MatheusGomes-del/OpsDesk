from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.session import get_db_engine

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", summary="Process liveness")
async def live() -> dict[str, str]:
    """Report that the HTTP process is responding."""
    return {"status": "ok"}


@router.get("/ready", summary="Service readiness")
async def ready(engine: AsyncEngine = Depends(get_db_engine)) -> dict[str, str]:
    """Report readiness after checking the required PostgreSQL dependency."""
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail={"status": "not_ready"},
        ) from error

    return {"status": "ready"}
