"""FastAPI application entrypoint listening on 127.0.0.1 and serving frontend + API."""

from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import AsyncIterator

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.field_crypto import ensure_field_encryption_key
from backend.platform_store import DEFAULT_PLATFORM_DB_PATH, PlatformStore
from backend.rate_limit import DevelopmentRateLimiter
from backend.routes import router as sop_router
from backend.run_manager import RunManager
from backend.student_routes import router as student_router
from campuscare.config import DEFAULT_CONFIG_PATH
from campuscare.errors import CampusCareError


def create_app(
    *,
    env_path: Path = Path(".env"),
    platform_db_path: Path | None = None,
    run_manager: RunManager | None = None,
    run_async: bool = True,
) -> FastAPI:
    """Create the student application and independent SOP workspace."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if Path(env_path).exists():
            from dotenv import load_dotenv

            load_dotenv(env_path, override=False)
        resolved_db_path = platform_db_path or Path(
            os.getenv("CAMPUSCARE_DB_PATH", str(DEFAULT_PLATFORM_DB_PATH))
        )
        ensure_field_encryption_key(resolved_db_path, Path(env_path))
        application.state.platform_store = PlatformStore(resolved_db_path)
        application.state.run_manager.recover_interrupted_runs()
        yield

    application = FastAPI(
        title="CampusCare AI",
        description=(
            "CampusCare provides a student safety-guidance workflow and an "
            "independent, human-reviewed SOP generation pipeline."
        ),
        version="0.4.0",
        lifespan=lifespan,
    )
    application.state.rate_limiter = DevelopmentRateLimiter()
    application.state.run_manager = run_manager or RunManager(env_path=env_path)
    application.state.run_async = run_async
    application.state.default_config_path = DEFAULT_CONFIG_PATH

    @application.middleware("http")
    async def apply_development_rate_limit(request: Request, call_next):
        """Bound API traffic without trusting forwarded client-IP headers."""
        client_ip = request.client.host if request.client else "unknown"
        retry_after = application.state.rate_limiter.retry_after(
            client_ip, request.url.path
        )
        if retry_after is not None:
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": str(retry_after)},
                content={
                    "error": {
                        "code": "RATE_LIMITED",
                        "message": "Too many requests.",
                        "fix": "Wait for the retry interval and try again.",
                    }
                },
            )
        return await call_next(request)

    @application.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        del request
        fields = [
            ".".join(str(part) for part in err.get("loc", ()))
            for err in exc.errors()
        ]
        detail = ", ".join(fields) if fields else "request body"
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "INVALID_REQUEST",
                    "message": f"Missing or invalid input in {detail}.",
                    "fix": "Check all required fields and try again.",
                }
            },
        )

    @application.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        del request
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": f"HTTP_{exc.status_code}",
                    "message": str(exc.detail),
                    "fix": "Check the endpoint URL and request parameters.",
                }
            },
        )

    @application.exception_handler(CampusCareError)
    async def handle_campuscare_error(
        request: Request, exc: CampusCareError
    ) -> JSONResponse:
        del request
        return JSONResponse(status_code=400, content=exc.to_dict())

    @application.exception_handler(Exception)
    async def handle_unexpected_error(
        request: Request, exc: Exception
    ) -> JSONResponse:
        del request, exc
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "An unexpected server error occurred.",
                    "fix": "Retry in mock mode or inspect local run logs.",
                }
            },
        )

    application.include_router(student_router)
    application.include_router(sop_router)

    student_assets = Path("frontend/student-assets")
    if student_assets.is_dir():
        application.mount(
            "/static", StaticFiles(directory=str(student_assets)), name="static"
        )
    sop_frontend = Path("frontend")
    if sop_frontend.is_dir():
        application.mount(
            "/sop-static", StaticFiles(directory=str(sop_frontend)), name="sop-static"
        )

    return application


app = create_app()

if __name__ == "__main__":
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000, reload=False)
