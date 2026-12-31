from contextlib import asynccontextmanager
import re
import secrets

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from starlette_csrf import CSRFMiddleware

from workout_tracker.api.chat import router as chat_router
from workout_tracker.api.uploads import router as uploads_router
from workout_tracker.api.workouts import router as workouts_router
from workout_tracker.config import Settings, get_settings
from workout_tracker.db import database_backend_name, get_repository
from workout_tracker.schemas import HealthResponse
from workout_tracker.web.routes import STATIC_DIR, HardenedStaticFiles, router as web_router


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Initialize database tables on application startup."""
    settings_provider = application.dependency_overrides.get(get_settings, get_settings)
    app_settings = settings_provider()
    get_repository(app_settings).init_db()
    yield


def create_app(app_settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application."""
    application = FastAPI(
        title="Workout Tracker",
        description="Extract and store strength-training workouts from app screenshots.",
        version="0.1.0",
        lifespan=lifespan,
    )
    if app_settings is not None:
        application.dependency_overrides[get_settings] = lambda: app_settings

    active_settings = app_settings or get_settings()
    application.add_middleware(
        CSRFMiddleware,
        secret=active_settings.csrf_secret_key or secrets.token_urlsafe(32),
        exempt_urls=[re.compile(r"^(?!/workouts/[^/]+/chat(?:/summary)?$)")],
        cookie_samesite="lax",
    )
    if active_settings.cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=active_settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    def _active_provider(current_settings: Settings) -> str:
        if current_settings.mock_bedrock:
            return "mock"
        return current_settings.extraction_provider

    @application.get("/health", response_model=HealthResponse, tags=["health"])
    def health(current_settings: Settings = Depends(get_settings)) -> HealthResponse:
        return HealthResponse(
            status="ok",
            extraction_provider=_active_provider(current_settings),
            mock_bedrock=current_settings.mock_bedrock,
            database_backend=database_backend_name(current_settings.database_url),
        )

    @application.get("/ready", response_model=HealthResponse, tags=["health"])
    def ready(current_settings: Settings = Depends(get_settings)) -> HealthResponse:
        try:
            get_repository(current_settings).ping()
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database is not ready.",
            ) from exc
        return HealthResponse(
            status="ready",
            extraction_provider=_active_provider(current_settings),
            mock_bedrock=current_settings.mock_bedrock,
            database_backend=database_backend_name(current_settings.database_url),
        )

    application.include_router(web_router)
    application.mount("/static", HardenedStaticFiles(directory=STATIC_DIR), name="static")
    application.include_router(uploads_router)
    application.include_router(workouts_router)
    application.include_router(chat_router)
    return application


app = create_app()
