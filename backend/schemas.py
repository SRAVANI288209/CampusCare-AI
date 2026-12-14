"""Pydantic v2 API request and response schemas with OpenAPI examples."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from campuscare.models import (
    CitationRegistryEntry,
    EvaluationReport,
    FailureReport,
    SOPDocument,
    SourceEntry,
    ValidationReport,
)


class ErrorDetail(BaseModel):
    """Structured error body returned on all API errors."""

    code: str
    message: str
    fix: str


class ErrorEnvelope(BaseModel):
    """Standard error wrapper required by all endpoints."""

    error: ErrorDetail

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "error": {
                    "code": "INVALID_RUN_ID",
                    "message": "Run ID 'bad_id' is not valid.",
                    "fix": "Use a run ID returned by POST /api/runs.",
                }
            }
        }
    )


class HealthResponse(BaseModel):
    """Response for GET /api/health."""

    status: str
    openai_key_set: bool

    model_config = ConfigDict(
        json_schema_extra={"example": {"status": "ok", "openai_key_set": False}}
    )


class SourcesResponse(BaseModel):
    """Response for GET /api/sources."""

    sources: list[SourceEntry]


class RunCreateRequest(BaseModel):
    """Request body for POST /api/runs."""

    college: dict[str, Any]
    contacts: dict[str, Any]
    national_contacts: list[str] = Field(default_factory=lambda: ["SRC-005", "SRC-006"])
    settings: dict[str, Any] = Field(
        default_factory=lambda: {"pass_mark": 85, "max_revisions": 3, "language": "en"}
    )
    provider: Literal["mock", "openai"] = "mock"
    mock_scenario: Literal["pass_first_time", "needs_one_fix", "never_safe"] = (
        "needs_one_fix"
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "college": {
                    "name": "Sunrise Valley College (Synthetic)",
                    "city": "Hyderabad",
                    "state": "Telangana",
                    "student_count": 2400,
                    "has_hostel": True,
                },
                "contacts": {
                    "counsellor": {
                        "role": "College Counsellor",
                        "phone": "DEMO-0001",
                        "hours": "09:00-17:00",
                    },
                    "medical_officer": {
                        "role": "Medical Officer",
                        "phone": "DEMO-0002",
                        "hours": "24x7",
                    },
                    "hostel_warden": {
                        "role": "Hostel Warden",
                        "phone": "DEMO-0003",
                        "hours": "24x7",
                    },
                    "security": {
                        "role": "Security Control Room",
                        "phone": "DEMO-0004",
                        "hours": "24x7",
                    },
                    "dean": {
                        "role": "Dean of Student Affairs",
                        "phone": "DEMO-0005",
                        "hours": "09:00-18:00",
                    },
                    "nearest_hospital": {
                        "name": "Demo General Hospital (Synthetic)",
                        "phone": "DEMO-0006",
                    },
                },
                "national_contacts": ["SRC-005", "SRC-006"],
                "settings": {"pass_mark": 85, "max_revisions": 3, "language": "en"},
                "provider": "mock",
                "mock_scenario": "needs_one_fix",
            }
        }
    )


class RunCreateResponse(BaseModel):
    """Response for POST /api/runs (HTTP 202)."""

    run_id: str
    status: str

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"run_id": "run_20261210_150000_ab12cd", "status": "queued"}
        }
    )


class RunSummary(BaseModel):
    """Summary entry for GET /api/runs."""

    run_id: str
    status: str
    college_name: str | None = None
    total_marks: int | None = None
    revision_count: int = 0
    decision: str | None = None


class RunListResponse(BaseModel):
    """Response for GET /api/runs."""

    runs: list[RunSummary]


class RunProgressResponse(BaseModel):
    """Progress response for GET /api/runs/{run_id}."""

    run_id: str
    status: str
    current_step: str | None = None
    finished_steps: list[str] = Field(default_factory=list)
    try_number: int = 1
    revision_count: int = 0
    max_tries: int = 3
    agent_states: dict[str, str] = Field(default_factory=dict)
    error: dict[str, str] | None = None
    reviewer_role: str | None = None
    review_note: str | None = None
    reviewed_at: str | None = None


class RunResultResponse(BaseModel):
    """Full SOP and evaluation result for GET /api/runs/{run_id}/result."""

    run_id: str
    status: str
    sop: SOPDocument
    evaluation: EvaluationReport
    validation: ValidationReport
    citations: list[CitationRegistryEntry]
    sources: list[SourceEntry]
    failure_report: FailureReport | None = None
    can_approve: bool
    approval_block_reason: str | None = None
    available_files: list[str] = Field(default_factory=list)


class ReviewRequest(BaseModel):
    """Request body for POST /api/runs/{run_id}/review."""

    decision: Literal["approved", "rejected"]
    reviewer_role: str
    note: str = ""

    @field_validator("reviewer_role")
    @classmethod
    def check_role_non_empty(cls, value: str) -> str:
        """Ensure reviewer_role is provided."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("reviewer_role must not be empty")
        return cleaned

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "decision": "rejected",
                "reviewer_role": "Principal / Nodal Officer",
                "note": "Checked chapters; awaiting source verification.",
            }
        }
    )


class ReviewResponse(BaseModel):
    """Response for POST /api/runs/{run_id}/review."""

    run_id: str
    status: str
    reviewer_role: str
    review_note: str
    reviewed_at: str
