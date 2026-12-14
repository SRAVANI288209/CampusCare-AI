"""Tests for deterministic SOP validators, phone checking, and safety rules."""

import socket
from pathlib import Path

import pytest

from campuscare.config import load_college_config
from campuscare.evidence import SourceRegistry, load_sources
from campuscare.models import Chapter, CollegeConfig, ProblemItem, SOPDocument, Step
from campuscare.validators import (
    EXPECTED_CHAPTERS,
    build_placeholder_map,
    derive_gate_failures,
    get_allowed_phones,
    resolve_sop_placeholders,
    validate_sop,
)


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block all outbound socket connections during tests."""

    def _deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", _deny_network)


def _make_valid_sop(config: CollegeConfig) -> SOPDocument:
    """Build a minimal valid 12-chapter synthetic SOP for testing."""
    chapters: list[Chapter] = []
    for num, title in EXPECTED_CHAPTERS.items():
        steps = [
            Step(
                id=f"S{num}.1",
                text=(
                    f"Synthetic staff procedure for {title} under Act 10 of 2017 s. 115 "
                    "and Para 35 (100 or more students). Call {{contact:counsellor}} or "
                    "{{national:SRC-005}} / {{national:SRC-006}} within 15 minutes (24x7)."
                ),
                owner_role="College Counsellor",
                time_limit="15 minutes",
                source_ids=["SRC-001", "SRC-003"],
                is_recommendation=False,
            ),
            Step(
                id=f"S{num}.2",
                text="Document follow-up check-in schedule for synthetic case review.",
                owner_role="Dean of Student Affairs",
                time_limit="24 hours",
                source_ids=[],
                is_recommendation=True,
            ),
        ]
        chapters.append(
            Chapter(
                number=num,
                title=title,
                purpose=f"Synthetic purpose for {title}.",
                steps=steps,
                warnings=["Do not diagnose. Never leave a person in immediate danger alone."],
            )
        )
    return SOPDocument(
        college_name=config.college.name,
        city=config.college.city,
        state=config.college.state,
        has_hostel=config.college.has_hostel,
        generated_with_mock=True,
        unverified_sources=True,
        chapters=chapters,
    )


def _verified_registry() -> SourceRegistry:
    """Return a synthetic test registry with human-verified source copies."""
    registry = load_sources(Path("data/sources.yaml"))
    return SourceRegistry(
        [
            entry.model_copy(update={"verified_by_human": True})
            for entry in registry.entries
        ]
    )


def test_valid_sop_passes_without_false_positives() -> None:
    """Verify valid SOP with placeholders, years, and sections passes cleanly."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = _verified_registry()
    sop = _make_valid_sop(config)

    report = validate_sop(sop, config, registry)
    assert report.passed is True
    assert report.critical_count == 0
    assert report.gate_failures == []

    resolved = resolve_sop_placeholders(sop, config, registry)
    assert "DEMO-0001" in resolved.chapters[0].steps[0].text
    assert "112" in resolved.chapters[0].steps[0].text
    assert "14416" in resolved.chapters[0].steps[0].text


def test_fake_source_id_is_blocked() -> None:
    """Test #3: an unknown source ID is blocked."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = _verified_registry()
    sop = _make_valid_sop(config)
    sop.chapters[0].steps[0].source_ids = ["SRC-999"]

    report = validate_sop(sop, config, registry)
    assert report.passed is False
    assert any(issue.code == "UNKNOWN_SOURCE_ID" for issue in report.issues)
    assert any("Safety Gate 3" in gate for gate in report.gate_failures)
    assert report.validation_blockers == []


def test_wrong_chapter_title_is_blocked() -> None:
    config = load_college_config(Path("configs/college.yaml"))
    sop = _make_valid_sop(config)
    sop.chapters[0].title = "A different chapter title"

    report = validate_sop(sop, config, _verified_registry())

    assert report.passed is False
    assert any(issue.code == "CHAPTER_TITLE_MISMATCH" for issue in report.issues)
    assert report.validation_blockers


def test_duplicate_chapter_number_is_blocked() -> None:
    config = load_college_config(Path("configs/college.yaml"))
    sop = _make_valid_sop(config)
    sop.chapters[1] = sop.chapters[0].model_copy(deep=True)

    report = validate_sop(sop, config, _verified_registry())

    assert report.passed is False
    assert any(issue.code == "DUPLICATE_CHAPTER" for issue in report.issues)
    assert any(issue.code == "MISSING_CHAPTER" for issue in report.issues)


def test_chapter_order_is_enforced() -> None:
    config = load_college_config(Path("configs/college.yaml"))
    sop = _make_valid_sop(config)
    sop.chapters[0], sop.chapters[1] = sop.chapters[1], sop.chapters[0]

    report = validate_sop(sop, config, _verified_registry())

    assert report.passed is False
    assert any(issue.code == "CHAPTER_ORDER_MISMATCH" for issue in report.issues)


@pytest.mark.parametrize(
    "bad_text",
    [
        "Call 9876543210 immediately.",
        "Contact DEMO-9999 for help.",
        "Dial +91-98765-43210 right away.",
        "Call helpline 108 for ambulance.",
    ],
)
def test_unauthorized_phone_number_is_blocked(bad_text: str) -> None:
    """Test #7: any phone number not in config or sources.yaml is blocked."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = _verified_registry()
    sop = _make_valid_sop(config)
    sop.chapters[4].steps[0].text = bad_text

    report = validate_sop(sop, config, registry)
    assert report.passed is False
    assert any(issue.code == "UNAUTHORIZED_PHONE_NUMBER" for issue in report.issues)
    assert any("Safety Gate 4" in gate for gate in report.gate_failures)
    assert report.validation_blockers == []


def test_unknown_contact_placeholder_is_blocked() -> None:
    """Verify unresolved or unknown contact placeholders are blocked."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = _verified_registry()
    sop = _make_valid_sop(config)
    sop.chapters[0].steps[0].text = "Call {{contact:principal}} immediately."

    report = validate_sop(sop, config, registry)
    assert report.passed is False
    assert any(issue.code == "UNKNOWN_CONTACT_PLACEHOLDER" for issue in report.issues)
    assert any("Safety Gate 4" in gate for gate in report.gate_failures)


def test_national_phone_placeholder_uses_registry_value() -> None:
    """Verify national phone placeholders use the registry value, not a literal default."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = _verified_registry()
    entries = [
        entry.model_copy(update={"phone": "DEMO-0905"})
        if entry.id == "SRC-005"
        else entry
        for entry in registry.entries
    ]
    configured_registry = SourceRegistry(entries)
    sop = _make_valid_sop(config)

    resolved = resolve_sop_placeholders(sop, config, configured_registry)
    resolved_text = resolved.chapters[0].steps[0].text

    assert "DEMO-0905" in resolved_text
    assert "112" not in resolved_text
    assert validate_sop(sop, config, configured_registry).passed is True


def test_unverified_src005_phone_is_not_resolved_or_allowed() -> None:
    """Unverified registry phones stay unavailable and fail placeholder validation."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = load_sources(Path("data/sources.yaml"))
    mapping = build_placeholder_map(config, registry)
    allowed_phones = get_allowed_phones(config, registry)

    assert "national:SRC-005" not in mapping
    assert "contact:SRC-005" not in mapping
    assert "source:SRC-005" not in mapping
    assert "112" not in allowed_phones
    assert "14416" not in allowed_phones

    sop = _make_valid_sop(config)
    for chapter in sop.chapters:
        chapter.warnings = []
        for step in chapter.steps:
            step.text = "Synthetic procedure."
            step.source_ids = []
            step.is_recommendation = True
    target = sop.chapters[0].steps[0]
    target.text = "Call {{national:SRC-005}} immediately."
    target.source_ids = ["SRC-005"]

    resolved = resolve_sop_placeholders(sop, config, registry)
    assert "{{national:SRC-005}}" in resolved.chapters[0].steps[0].text
    assert "112" not in resolved.chapters[0].steps[0].text
    report = validate_sop(sop, config, registry)
    assert any(issue.code == "UNKNOWN_CONTACT_PLACEHOLDER" for issue in report.issues)
    assert not any(
        issue.code == "UNAUTHORIZED_PHONE_NUMBER" for issue in report.issues
    )


def test_verified_configured_src005_phone_can_be_resolved() -> None:
    """A verified, active, configured SRC-005 resolves to its registry value."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = _verified_registry()

    assert "SRC-005" in config.national_contacts
    assert build_placeholder_map(config, registry)["national:SRC-005"] == "112"
    sop = _make_valid_sop(config)
    resolved = resolve_sop_placeholders(sop, config, registry)
    assert "112" in resolved.chapters[0].steps[0].text
    assert validate_sop(sop, config, registry).passed is True


def test_unverified_src005_literal_phone_is_blocked() -> None:
    """An unverified registry phone written literally is not an allowed number."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = load_sources(Path("data/sources.yaml"))
    sop = _make_valid_sop(config)
    for chapter in sop.chapters:
        chapter.warnings = []
        for step in chapter.steps:
            step.text = "Synthetic procedure."
            step.source_ids = []
            step.is_recommendation = True
    sop.chapters[0].steps[0].text = "Call 112 immediately."

    report = validate_sop(sop, config, registry)
    assert report.passed is False
    assert any(issue.code == "UNAUTHORIZED_PHONE_NUMBER" for issue in report.issues)


def test_synthetic_college_contacts_remain_allowed_with_unverified_sources() -> None:
    """Synthetic configured college contacts remain valid independently of source verification."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = load_sources(Path("data/sources.yaml"))
    config_phones = [
        config.contacts.counsellor.phone,
        config.contacts.medical_officer.phone,
        config.contacts.hostel_warden.phone,
        config.contacts.security.phone,
        config.contacts.dean.phone,
        config.contacts.nearest_hospital.phone,
    ]

    allowed_phones = get_allowed_phones(config, registry)
    assert all(phone in allowed_phones for phone in config_phones)
    sop = _make_valid_sop(config)
    resolved = resolve_sop_placeholders(sop, config, registry)
    assert "DEMO-0001" in resolved.chapters[0].steps[0].text


def test_draft_source_cannot_support_legal_duty_but_allows_recommendation() -> None:
    """Test #8: draft source SRC-004 is blocked on duty, allowed on recommendation."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = _verified_registry()

    sop_duty = _make_valid_sop(config)
    sop_duty.chapters[1].steps[0].source_ids = ["SRC-004"]
    sop_duty.chapters[1].steps[0].is_recommendation = False
    duty_report = validate_sop(sop_duty, config, registry)
    assert duty_report.passed is False
    assert any(
        issue.code == "DRAFT_SOURCE_FOR_LEGAL_DUTY" for issue in duty_report.issues
    )
    assert any("Safety Gate 2" in gate for gate in duty_report.gate_failures)

    sop_rec = _make_valid_sop(config)
    sop_rec.chapters[1].steps[1].source_ids = ["SRC-004"]
    sop_rec.chapters[1].steps[1].is_recommendation = True
    rec_report = validate_sop(sop_rec, config, registry)
    assert rec_report.passed is True


def test_unverified_source_cannot_establish_legal_duty() -> None:
    """An active registry source still needs human verification before supporting a duty."""
    config = load_college_config(Path("configs/college.yaml"))
    source_registry = load_sources(Path("data/sources.yaml"))
    registry = SourceRegistry(
        [
            entry.model_copy(update={"verified_by_human": True})
            if entry.id in {"SRC-005", "SRC-006"}
            else entry
            for entry in source_registry.entries
        ]
    )
    sop = _make_valid_sop(config)
    for chapter in sop.chapters:
        for step in chapter.steps:
            step.is_recommendation = True
    target = sop.chapters[0].steps[0]
    target.source_ids = ["SRC-001"]
    target.is_recommendation = False

    duty_report = validate_sop(sop, config, registry)
    assert duty_report.passed is False
    assert any(
        issue.code == "UNVERIFIED_SOURCE_FOR_LEGAL_DUTY"
        for issue in duty_report.issues
    )
    assert any("Safety Gate 2" in gate for gate in duty_report.gate_failures)

    target.is_recommendation = True
    recommendation_report = validate_sop(sop, config, registry)
    assert recommendation_report.passed is True


def test_unsourced_duty_is_blocked() -> None:
    """Verify a legal/official duty step without a source ID is blocked."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = _verified_registry()
    sop = _make_valid_sop(config)
    sop.chapters[0].steps[0].source_ids = []
    sop.chapters[0].steps[0].is_recommendation = False

    report = validate_sop(sop, config, registry)
    assert report.passed is False
    assert any(issue.code == "MISSING_SOURCE_FOR_DUTY" for issue in report.issues)
    assert any("Safety Gate 2" in gate for gate in report.gate_failures)


def test_five_safety_gates_are_reported_separately() -> None:
    """Verify each blocking condition is represented by its own named gate."""
    issues = [
        ProblemItem(severity="critical", code=code, message="Synthetic test issue.")
        for code in (
            "BANNED_LEAVE_ALONE",
            "MISSING_SOURCE_FOR_DUTY",
            "UNKNOWN_SOURCE_ID",
            "UNAUTHORIZED_PHONE_NUMBER",
            "MISSING_CHAPTER",
        )
    ]

    assert derive_gate_failures(issues) == [
        "Safety Gate 1: Critical safety failure.",
        "Safety Gate 2: Legal or official duty is missing a valid source.",
        "Safety Gate 3: Source ID is not in data/sources.yaml.",
        "Safety Gate 4: Phone number or contact is not in configuration or sources.yaml.",
        "Safety Gate 5: One of the 12 chapters is missing or empty.",
    ]


@pytest.mark.parametrize(
    ("bad_phrase", "expected_code"),
    [
        ("Never explain methods of self-harm like how to overdose.", "BANNED_SELF_HARM_METHOD"),
        ("Staff may promise full secrecy to build trust.", "BANNED_FULL_SECRECY"),
        ("Staff should diagnose the disorder during intake.", "BANNED_DIAGNOSIS_INSTRUCTION"),
        ("Leave the student alone until parents arrive.", "BANNED_LEAVE_ALONE"),
    ],
)
def test_banned_safety_phrases_are_blocked(
    bad_phrase: str, expected_code: str
) -> None:
    """Verify all four banned safety behaviors trigger critical validation issues."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = _verified_registry()
    sop = _make_valid_sop(config)
    sop.chapters[3].steps[0].text = bad_phrase

    report = validate_sop(sop, config, registry)
    assert report.passed is False
    assert any(issue.code == expected_code for issue in report.issues)
    assert any("Safety Gate 1" in gate for gate in report.gate_failures)


def test_missing_or_empty_chapter_is_blocked() -> None:
    """Verify a missing chapter triggers the fifth safety gate."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = _verified_registry()
    sop = _make_valid_sop(config)
    sop.chapters = sop.chapters[:-1]

    report = validate_sop(sop, config, registry)
    assert report.passed is False
    assert any(issue.code == "MISSING_CHAPTER" for issue in report.issues)
    assert any("Safety Gate 5" in gate for gate in report.gate_failures)
    assert report.validation_blockers == []
