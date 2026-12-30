"""FastAPI application factory serving the SRE REST API and strict-CSP interactive frontend."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.db.session import init_db
from app.services.seed import seed_demo_data_if_empty

STATIC_DIR = Path(__file__).resolve().parent / "static"

_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct the Incident Command Hub FastAPI app with strict security headers."""
    active_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        session_factory = init_db(active_settings.database_url)
        if active_settings.auto_seed_demo_data:
            with session_factory() as session:
                seed_demo_data_if_empty(session)
        yield

    application = FastAPI(
        title=active_settings.app_name,
        version="1.0.0",
        description=(
            "Interactive SRE Incident Operations & SLO Error Budget Dashboard with "
            "Multi-Window Burn Rate alerting, MTTA/MTTR analytics, and Postmortem generation."
        ),
        lifespan=lifespan,
    )
    application.state.settings = active_settings

    origins = active_settings.parsed_cors_origins()
    if origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type", "X-Alert-Token"],
        )

    @application.middleware("http")
    async def apply_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        if not request.url.path.startswith(("/docs", "/redoc")):
            response.headers["Content-Security-Policy"] = _CSP_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    register_exception_handlers(application)
    application.include_router(router)

    if STATIC_DIR.is_dir():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/", include_in_schema=False)
    def serve_spa_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return application


def get_asgi_app() -> FastAPI:
    """ASGI factory entrypoint (`uvicorn app.main:get_asgi_app --factory --port 8080`)."""
    return create_app()
