"""Pydantic v2 data models for CampusCare AI."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


def _require_non_empty(value: str) -> str:
    """Validate that a string field is not blank."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("must not be empty")
    return cleaned


class ContactInfo(BaseModel):
    """Campus staff role contact entry."""

    role: str
    phone: str
    hours: str

    @field_validator("role", "phone", "hours")
    @classmethod
    def check_non_empty(cls, value: str) -> str:
        """Ensure contact fields contain non-empty text."""
        return _require_non_empty(value)


class HospitalContact(BaseModel):
    """Nearest hospital contact entry."""

    name: str
    phone: str

    @field_validator("name", "phone")
    @classmethod
    def check_non_empty(cls, value: str) -> str:
        """Ensure hospital fields contain non-empty text."""
        return _require_non_empty(value)


class CollegeDetails(BaseModel):
    """Core college profile details."""

    name: str
    city: str
    state: str
    student_count: int = Field(gt=0)
    has_hostel: bool

    @field_validator("name", "city", "state")
    @classmethod
    def check_non_empty(cls, value: str) -> str:
        """Ensure text fields contain non-empty values."""
        return _require_non_empty(value)


class ContactsConfig(BaseModel):
    """Required college emergency and support contacts."""

    counsellor: ContactInfo
    medical_officer: ContactInfo
    hostel_warden: ContactInfo
    security: ContactInfo
    dean: ContactInfo
    nearest_hospital: HospitalContact


class SettingsConfig(BaseModel):
    """Workflow evaluation and revision settings."""

    pass_mark: int = Field(ge=0, le=100)
    max_revisions: int = Field(ge=1, le=3)
    language: str

    @field_validator("language")
    @classmethod
    def check_language(cls, value: str) -> str:
        """Ensure language code is non-empty."""
        return _require_non_empty(value)


class MockConfig(BaseModel):
    """Deterministic mock mode configuration."""

    scenario: Literal["pass_first_time", "needs_one_fix", "never_safe"]


class CollegeConfig(BaseModel):
    """Root validated model for configs/college.yaml."""

    college: CollegeDetails
    contacts: ContactsConfig
    national_contacts: list[str] = Field(min_length=1)
    settings: SettingsConfig
    mock: MockConfig


class SourceEntry(BaseModel):
    """Single legal, guideline, or helpline record from data/sources.yaml."""

    id: str
    authority: str
    title: str
    date: str | None = None
    provision: str | None = None
    page: str | None = None
    url: str
    evidence: str
    jurisdiction: str
    status: str
    phone: str | None = None
    verified_by_human: bool
    verified_on: str | None = None


class Step(BaseModel):
    """One actionable step inside an SOP chapter."""

    id: str
    text: str
    owner_role: str
    time_limit: str
    source_ids: list[str] = Field(default_factory=list)
    is_recommendation: bool = False


class Chapter(BaseModel):
    """One structured chapter of the 12-chapter SOP."""

    number: int = Field(ge=1, le=12)
    title: str
    purpose: str
    steps: list[Step]
    warnings: list[str] = Field(default_factory=list)


class SOPDocument(BaseModel):
    """Complete 12-chapter Mental Wellness Crisis Response SOP."""

    college_name: str
    city: str
    state: str
    has_hostel: bool
    generated_with_mock: bool = False
    unverified_sources: bool = True
    chapters: list[Chapter]


class ResearchChapterSources(BaseModel):
    """Recommended source IDs mapped to one chapter."""

    chapter_number: int = Field(ge=1, le=12)
    source_ids: list[str] = Field(default_factory=list)
    notes: str = ""


class ResearchOutput(BaseModel):
    """Output schema for the Research agent."""

    chapter_sources: list[ResearchChapterSources]


class ChapterOutline(BaseModel):
    """Outline for a single SOP chapter produced by Planning."""

    number: int = Field(ge=1, le=12)
    title: str
    purpose: str
    key_points: list[str]
    source_ids: list[str] = Field(default_factory=list)


class PlanningOutput(BaseModel):
    """Output schema for the Planning agent."""

    chapters: list[ChapterOutline]


class ProblemItem(BaseModel):
    """Single issue reported by Safety, Compliance, or code validators."""

    severity: Literal["critical", "major", "minor"]
    chapter_number: int | None = None
    step_id: str | None = None
    code: str
    message: str


class SafetyOutput(BaseModel):
    """Output schema for the Safety agent."""

    problems: list[ProblemItem] = Field(default_factory=list)


class ComplianceOutput(BaseModel):
    """Output schema for the Compliance agent."""

    problems: list[ProblemItem] = Field(default_factory=list)


class RubricLineScore(BaseModel):
    """Score and reason for one line of the 100-mark rubric."""

    key: str
    label: str
    max_marks: int = Field(gt=0)
    marks: int = Field(ge=0)
    reason: str


class EvaluatorOutput(BaseModel):
    """Output schema for the Evaluator agent (no total or pass/fail decision)."""

    rubric_scores: list[RubricLineScore]
    weak_chapters: list[int] = Field(default_factory=list)
    summary: str


class RevisionOutput(BaseModel):
    """Output schema for the Revision agent containing updated chapters only."""

    chapters: list[Chapter]


class ValidationReport(BaseModel):
    """Combined results of code validators and safety/compliance checks."""

    passed: bool
    critical_count: int = 0
    major_count: int = 0
    minor_count: int = 0
    issues: list[ProblemItem] = Field(default_factory=list)
    gate_failures: list[str] = Field(default_factory=list)
    validation_blockers: list[str] = Field(default_factory=list)


class EvaluationReport(BaseModel):
    """Final Python-computed score, band, gates, and review readiness."""

    total_marks: int
    max_marks: int = 100
    band: str
    decision: str
    passed: bool
    is_mock: bool
    demo_label: str | None = None
    unverified_sources_label: str | None = None
    rubric_scores: list[RubricLineScore]
    gate_failures: list[str] = Field(default_factory=list)
    validation_blockers: list[str] = Field(default_factory=list)
    weak_chapters: list[int] = Field(default_factory=list)


class CitationRegistryEntry(BaseModel):
    """Citation summary entry exported to citation_registry.json."""

    source_id: str
    title: str
    authority: str
    url: str
    status: str
    verified_by_human: bool
    cited_in_chapters: list[int] = Field(default_factory=list)


class AuditEntry(BaseModel):
    """Single step audit record written to audit_log.json."""

    timestamp: str
    step: str
    agent: str
    provider: str
    try_number: int
    result: str
    text_hash: str


class RunStatus(BaseModel):
    """Persisted progress and review state written to status.json."""

    run_id: str
    status: Literal[
        "queued",
        "running",
        "ready_for_review",
        "stopped_needs_person",
        "failed",
        "approved",
        "rejected",
    ]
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


class FailureReport(BaseModel):
    """Failure summary exported to failure_report.json when a run stops."""

    run_id: str
    status: str
    reason: str
    try_number: int
    revision_count: int = 0
    gate_failures: list[str] = Field(default_factory=list)
    validation_blockers: list[str] = Field(default_factory=list)
    remaining_problems: list[ProblemItem] = Field(default_factory=list)
