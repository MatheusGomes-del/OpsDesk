from contextlib import asynccontextmanager

from fastapi import FastAPI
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
    application.state.settings = application_settings
    application.state.db_engine = create_db_engine(application_settings)
    application.state.db_session_factory = async_sessionmaker(
        application.state.db_engine,
        expire_on_commit=False,
    )
    application.include_router(api_router)
    return application
