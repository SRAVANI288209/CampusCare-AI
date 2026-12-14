"""SOP generation and human-review routes, independent of student accounts."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse

from backend.run_manager import RunManager
from backend.schemas import (
    ErrorEnvelope,
    HealthResponse,
    ReviewRequest,
    ReviewResponse,
    RunCreateRequest,
    RunCreateResponse,
    RunListResponse,
    RunProgressResponse,
    RunResultResponse,
    SourcesResponse,
)
from campuscare.config import DEFAULT_CONFIG_PATH, load_college_config
from campuscare.evidence import load_sources
from campuscare.providers.factory import has_openai_key

router = APIRouter()
SOP_FRONTEND_PATH = Path("frontend/index.html")


def _manager(request: Request) -> RunManager:
    """Retrieve the active RunManager attached to app.state."""
    return request.app.state.run_manager


@router.get("/sop", response_class=HTMLResponse, include_in_schema=False)
def sop_workspace() -> Any:
    """Serve the separate SOP generation and human-review workspace."""
    if SOP_FRONTEND_PATH.is_file():
        return FileResponse(SOP_FRONTEND_PATH)
    return HTMLResponse(content="<h1>SOP workspace unavailable</h1>", status_code=503)


@router.get("/api/health", response_model=HealthResponse, tags=["System"])
def health(request: Request) -> HealthResponse:
    """Report server health and whether an OpenAI API key is configured."""
    manager = _manager(request)
    return HealthResponse(
        status="ok", openai_key_set=has_openai_key(manager.env_path)
    )


@router.get("/api/config/default", tags=["Config"])
def get_default_config(request: Request) -> dict[str, Any]:
    """Return the validated default synthetic college configuration."""
    config_path: Path = getattr(
        request.app.state, "default_config_path", DEFAULT_CONFIG_PATH
    )
    return load_college_config(config_path).model_dump()


@router.get("/api/sources", response_model=SourcesResponse, tags=["Sources"])
def get_sources(request: Request) -> SourcesResponse:
    """Return the source registry with its current verification metadata."""
    registry = load_sources(_manager(request).sources_path)
    return SourcesResponse(sources=registry.entries)


@router.post(
    "/api/runs",
    response_model=RunCreateResponse,
    status_code=202,
    responses={400: {"model": ErrorEnvelope}, 422: {"model": ErrorEnvelope}},
    tags=["Runs"],
)
def create_run(body: RunCreateRequest, request: Request) -> RunCreateResponse:
    """Validate the supplied config and start an independent SOP run."""
    manager = _manager(request)
    status = manager.start_run(
        body,
        run_async=getattr(request.app.state, "run_async", True),
    )
    return RunCreateResponse(run_id=status.run_id, status=status.status)


@router.get("/api/runs", response_model=RunListResponse, tags=["Runs"])
def list_runs(request: Request) -> RunListResponse:
    """List past SOP runs saved under outputs/."""
    return RunListResponse(runs=_manager(request).list_runs())


@router.get(
    "/api/runs/{run_id}",
    response_model=RunProgressResponse,
    responses={400: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    tags=["Runs"],
)
def get_run_progress(run_id: str, request: Request) -> RunProgressResponse:
    """Return current progress, finished steps, revision counts, and status."""
    status = _manager(request).read_status(run_id)
    return RunProgressResponse(**status.model_dump())


@router.get(
    "/api/runs/{run_id}/result",
    response_model=RunResultResponse,
    responses={400: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    tags=["Runs"],
)
def get_run_result(run_id: str, request: Request) -> RunResultResponse:
    """Return generated chapters, evaluation, sources, and review readiness."""
    return _manager(request).get_result(run_id)


@router.get(
    "/api/runs/{run_id}/files/{file_name}",
    responses={400: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    tags=["Files"],
)
def download_run_file(run_id: str, file_name: str, request: Request) -> FileResponse:
    """Download an allowlisted generated file from outputs/{run_id}/."""
    target = _manager(request).get_download_path(run_id, file_name)
    return FileResponse(path=target, filename=file_name)


@router.post(
    "/api/runs/{run_id}/review",
    response_model=ReviewResponse,
    responses={400: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
    tags=["Review"],
)
def submit_review(
    run_id: str, body: ReviewRequest, request: Request
) -> ReviewResponse:
    """Save a human reviewer's decision, operational role, and note."""
    updated = _manager(request).save_review(
        run_id=run_id,
        decision=body.decision,
        reviewer_role=body.reviewer_role,
        note=body.note,
    )
    return ReviewResponse(
        run_id=updated.run_id,
        status=updated.status,
        reviewer_role=updated.reviewer_role or body.reviewer_role,
        review_note=updated.review_note or "",
        reviewed_at=updated.reviewed_at or "",
    )
