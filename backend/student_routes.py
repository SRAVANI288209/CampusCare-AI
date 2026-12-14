"""Student registration, authentication, behaviour reports, and follow-up APIs."""

import hashlib
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.platform_schemas import (
    LoginRequest,
    StudentAccountRegistrationRequest,
    StudentBehaviourReportRequest,
    StudentFollowUpRequest,
)
from backend.platform_store import PlatformStore
from backend.student_guidance import student_guidance

router = APIRouter(tags=["Student"])
_bearer = HTTPBearer(auto_error=False)
STUDENT_PAGE_PATH = Path("frontend/student.html")


def _store(request: Request) -> PlatformStore:
    return request.app.state.platform_store


def _current_student(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict[str, Any]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(401, "A valid bearer token is required.")
    user = _store(request).authenticate(credentials.credentials)
    if user["role"] != "student":
        raise HTTPException(403, "This account is not authorized for student features.")
    if user["must_change_password"]:
        raise HTTPException(403, "Change the temporary password before continuing.")
    return user


@router.get("/", include_in_schema=False)
@router.get("/student", include_in_schema=False)
def student_page() -> FileResponse:
    if not STUDENT_PAGE_PATH.is_file():
        raise HTTPException(503, "Student page is unavailable.")
    return FileResponse(STUDENT_PAGE_PATH)


@router.post("/api/students/register", status_code=201)
def register_student(
    body: StudentAccountRegistrationRequest, request: Request,
) -> dict[str, str]:
    return _store(request).register_standalone_student(
        name=body.name, email=body.email, password=body.password,
    )


@router.post("/api/auth/login")
def login_student(body: LoginRequest, request: Request) -> dict[str, Any]:
    return _store(request).login(
        body.email, body.password, allowed_roles={"student"},
    )


@router.post("/api/auth/logout")
def logout_student(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    user: dict[str, Any] = Depends(_current_student),
) -> dict[str, str]:
    if credentials is None:
        raise HTTPException(401, "A valid bearer token is required.")
    digest = hashlib.sha256(credentials.credentials.encode("ascii")).hexdigest()
    store = _store(request)
    with store.connect() as db:
        db.execute("DELETE FROM sessions WHERE token_hash=?", (digest,))
        store._audit(db, user["user_id"], user["college_id"], "logout", "session", None)
    return {"status": "logged_out"}


@router.post("/api/students/reports", status_code=201)
def create_behaviour_report(
    body: StudentBehaviourReportRequest,
    request: Request,
    user: dict[str, Any] = Depends(_current_student),
) -> dict[str, Any]:
    description = body.description.strip()
    first_sentence = re.split(r"(?<=[.!?])\s+", description, maxsplit=1)[0]
    excerpt = first_sentence[:237].rstrip()
    if len(first_sentence) > 240:
        excerpt += "..."
    summary = "Your description notes: " + excerpt
    return _store(request).create_student_report(
        user["user_id"], description, summary, student_guidance(description),
    )


@router.get("/api/students/reports")
def list_behaviour_reports(
    request: Request,
    user: dict[str, Any] = Depends(_current_student),
) -> dict[str, list[dict[str, Any]]]:
    return {"reports": _store(request).student_reports_for_user(user["user_id"])}


@router.post("/api/students/reports/{report_id}/follow-up")
def complete_report_follow_up(
    report_id: str,
    body: StudentFollowUpRequest,
    request: Request,
    user: dict[str, Any] = Depends(_current_student),
) -> dict[str, Any]:
    return _store(request).complete_student_follow_up(
        report_id, user["user_id"], body.response,
    )
