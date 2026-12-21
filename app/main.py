from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.db.session import create_db_engine


def create_app(settings: Settings | None = None) -> FastAPI:
    application_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        yield
        await application.state.db_engine.dispose()

    application = FastAPI(title=application_settings.app_name, lifespan=lifespan)

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exception: RequestValidationError
    ) -> JSONResponse:
        if request.url.path in {"/api/v1/auth/login", "/api/v1/auth/refresh"}:
            return JSONResponse(
                status_code=422,
                content={"detail": "Invalid login request"},
            )
        return await request_validation_exception_handler(request, exception)

    application.state.settings = application_settings
    application.state.db_engine = create_db_engine(application_settings)
    application.state.db_session_factory = async_sessionmaker(
        application.state.db_engine,
        expire_on_commit=False,
    )
    application.include_router(api_router)
    return application
