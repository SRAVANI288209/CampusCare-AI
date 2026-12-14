"""Validated request schemas for multi-college platform operations."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _email(value: str) -> str:
    """Normalize and validate an email address."""
    normalized = value.strip().lower()
    if len(normalized) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
        raise ValueError("Provide a valid email address.")
    return normalized


def _password(value: str) -> str:
    """Require a sufficiently long password for password-based accounts."""
    if len(value) < 12 or len(value) > 256 or not any(char.isalnum() for char in value):
        raise ValueError("Password must be 12 to 256 characters and contain a letter or digit.")
    return value


class StrictRequest(BaseModel):
    """Reject undeclared request fields to reduce accidental data acceptance."""

    model_config = ConfigDict(extra="forbid")


class BootstrapRequest(StrictRequest):
    """Create the initial platform administrator."""

    bootstrap_key: str = Field(min_length=1, max_length=256)
    email: str
    password: str
    _email_validator = field_validator("email")(_email)
    _password_validator = field_validator("password")(_password)


class CollegeRegistrationRequest(StrictRequest):
    """Register a college and its initial administrator."""

    name: str = Field(min_length=2, max_length=200)
    official_domain: str = Field(min_length=3, max_length=253)
    state: str = Field(min_length=2, max_length=100)
    admin_email: str
    admin_password: str
    _email_validator = field_validator("admin_email")(_email)
    _password_validator = field_validator("admin_password")(_password)

    @field_validator("official_domain")
    @classmethod
    def normalize_domain(cls, value: str) -> str:
        """Validate a domain-only value, not an email address or URL."""
        cleaned = value.strip().lower()
        labels = cleaned.split(".")
        if (
            len(labels) < 2
            or any(
                not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in labels
            )
            or len(labels[-1]) < 2
            or len(cleaned) > 253
        ):
            raise ValueError("Provide a valid official email domain.")
        return cleaned

    @field_validator("name", "state")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        """Reject whitespace-only institution fields."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field must not be blank.")
        return cleaned


class LoginRequest(StrictRequest):
    """Authenticate an existing account."""

    email: str
    password: str = Field(min_length=1, max_length=256)
    _email_validator = field_validator("email")(_email)


class CollegeAdminPasswordResetRequest(StrictRequest):
    """Set a temporary password for a specific college administrator."""

    admin_email: str
    temporary_password: str
    _email_validator = field_validator("admin_email")(_email)
    _password_validator = field_validator("temporary_password")(_password)


class ForcedPasswordChangeRequest(StrictRequest):
    """Replace a temporary password after its first successful sign-in."""

    new_password: str
    _password_validator = field_validator("new_password")(_password)


class CampusRequest(StrictRequest):
    """Create a college campus."""

    name: str = Field(min_length=2, max_length=160)
    city: str = Field(min_length=2, max_length=100)
    address: str = Field(default="", max_length=300)

    @field_validator("name", "city")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        """Reject whitespace-only campus fields."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field must not be blank.")
        return cleaned


class StudentRegistrationRequest(StrictRequest):
    """Register a student using institutional details."""

    email: str
    password: str
    college_id: str = Field(min_length=5, max_length=40)
    campus_id: str = Field(min_length=5, max_length=40)
    student_id: str = Field(min_length=1, max_length=80)
    department: str = Field(min_length=1, max_length=120)
    study_year: int = Field(ge=1, le=10)
    _email_validator = field_validator("email")(_email)
    _password_validator = field_validator("password")(_password)

    @field_validator("student_id", "department")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        """Reject whitespace-only student attributes."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field must not be blank.")
        return cleaned


class StudentAccountRegistrationRequest(StrictRequest):
    """Create a basic, standalone student account."""

    name: str = Field(min_length=1, max_length=120)
    email: str
    password: str
    _email_validator = field_validator("email")(_email)
    _password_validator = field_validator("password")(_password)

    @field_validator("name")
    @classmethod
    def reject_blank_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name must not be blank.")
        return cleaned


class StudentBehaviourReportRequest(StrictRequest):
    """Describe behaviour observed by the reporting student."""

    description: str = Field(min_length=1, max_length=5000)

    @field_validator("description")
    @classmethod
    def reject_blank_description(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Description must not be blank.")
        return cleaned


class StudentFollowUpRequest(StrictRequest):
    """Record the reporting student's 10-day follow-up."""

    response: str = Field(min_length=1, max_length=5000)

    @field_validator("response")
    @classmethod
    def reject_blank_response(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Follow-up response must not be blank.")
        return cleaned


class ResponderRequest(StrictRequest):
    """Create an unverified campus responder profile."""

    email: str
    password: str
    campus_id: str = Field(min_length=5, max_length=40)
    role: Literal[
        "security", "warden", "medical_officer", "counsellor", "student_welfare",
        "emergency_coordinator", "backup_responder",
    ]
    phone: str = Field(min_length=5, max_length=40)
    availability: str = Field(min_length=1, max_length=120)
    available: bool = False
    _email_validator = field_validator("email")(_email)
    _password_validator = field_validator("password")(_password)

    @field_validator("phone", "availability")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        """Reject whitespace-only contact details."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field must not be blank.")
        return cleaned


class VerificationRequest(StrictRequest):
    """Verify or revoke a responder record."""

    verified: bool


class StudentEmailOTPRequest(StrictRequest):
    """Verify ownership of a registered college email address."""

    email: str
    code: str = Field(pattern=r"^\d{6}$")
    _email_validator = field_validator("email")(_email)


class StudentEmailOTPResendRequest(StrictRequest):
    """Request a replacement enrollment code without revealing account status."""

    email: str
    _email_validator = field_validator("email")(_email)


class StudentVerificationRequest(StrictRequest):
    """Approve a student with an auditable reason when OTP verification failed."""

    verified: bool
    manual_verification_reason: Literal[
        "official_records_checked",
        "in_person_identity_checked",
        "institutional_contact_confirmed",
    ] | None = None


class AvailabilityRequest(StrictRequest):
    """Set a responder's current availability."""

    available: bool


class WellnessRequest(StrictRequest):
    """Submit a concern and explicitly opt into external LLM processing."""

    concern: str = Field(min_length=1, max_length=5000)
    subject: Literal["self", "other", "unsure"]
    campus_id: str = Field(min_length=5, max_length=40)
    location: str = Field(min_length=1, max_length=300)
    allow_external_processing: bool = False

    @field_validator("concern", "location")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        """Reject whitespace-only user content."""
        if not value.strip():
            raise ValueError("This field must not be blank.")
        return value.strip()


class IncidentUpdateRequest(StrictRequest):
    """Record a human acknowledgement or response milestone."""

    update_type: Literal[
        "acknowledged", "assigned", "reached_location", "medical_handover",
        "follow_up", "closed",
    ]
    note: str = Field(default="", max_length=2000)
    responder_id: str | None = Field(default=None, max_length=40)
