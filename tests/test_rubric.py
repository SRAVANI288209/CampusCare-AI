"""Tests for the 100-mark rubric, score bands, and 5 blocking safety gates."""

import socket
from pathlib import Path

import pytest

from campuscare.evidence import SourceRegistry, load_sources
from campuscare.models import (
    Chapter,
    EvaluatorOutput,
    ProblemItem,
    RubricLineScore,
    SOPDocument,
    Step,
    ValidationReport,
)
from campuscare.rubric import (
    MAX_TOTAL_MARKS,
    MOCK_DEMO_LABEL,
    RUBRIC_SPEC,
    UNVERIFIED_SOURCES_LABEL,
    can_human_approve,
    determine_band,
    evaluate_rubric,
)
from campuscare.validators import EXPECTED_CHAPTERS


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block all outbound socket connections during tests."""

    def _deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", _deny_network)


def _make_evaluator_output(marks_by_key: dict[str, int]) -> EvaluatorOutput:
    """Build an EvaluatorOutput matching the 7 rubric keys."""
    lines = [
        RubricLineScore(
            key=key,
            label=label,
            max_marks=max_marks,
            marks=marks_by_key[key],
            reason=f"Reason for {key}",
        )
        for key, label, max_marks in RUBRIC_SPEC
    ]
    return EvaluatorOutput(
        rubric_scores=lines,
        weak_chapters=[],
        summary="Synthetic rubric output",
    )


def _make_sop() -> SOPDocument:
    """Build a minimal 12-chapter SOP referencing SRC-001."""
    chapters = [
        Chapter(
            number=num,
            title=title,
            purpose=f"Purpose {num}",
            steps=[
                Step(
                    id=f"S{num}.1",
                    text="Synthetic step.",
                    owner_role="Counsellor",
                    time_limit="15 minutes",
                    source_ids=["SRC-001"],
                )
            ],
        )
        for num, title in EXPECTED_CHAPTERS.items()
    ]
    return SOPDocument(
        college_name="Sunrise Valley College (Synthetic)",
        city="Hyderabad",
        state="Telangana",
        has_hostel=True,
        chapters=chapters,
    )


def test_rubric_marks_add_to_100() -> None:
    """Test #6: rubric category max marks sum to exactly 100."""
    assert sum(max_marks for _, _, max_marks in RUBRIC_SPEC) == 100
    assert MAX_TOTAL_MARKS == 100


def test_scores_84_and_85_give_different_decisions() -> None:
    """Test #5: 84 fails ('Stopped: a person must check') and 85 passes ('Ready for human review')."""
    registry = load_sources(Path("data/sources.yaml"))
    sop = _make_sop()
    clean_validation = ValidationReport(passed=True)

    eval_84 = _make_evaluator_output(
        {
            "safety_escalation": 21,
            "evidence_citations": 17,
            "legal_privacy": 13,
            "clear_steps": 13,
            "completeness": 8,
            "roles": 8,
            "readability": 4,
        }
    )
    report_84 = evaluate_rubric(eval_84, clean_validation, sop, registry, pass_mark=85)
    assert report_84.total_marks == 84
    assert report_84.passed is False
    assert report_84.band == "fix the weak chapters"
    assert report_84.decision == "Stopped: a person must check"

    eval_85 = _make_evaluator_output(
        {
            "safety_escalation": 22,
            "evidence_citations": 17,
            "legal_privacy": 13,
            "clear_steps": 13,
            "completeness": 8,
            "roles": 8,
            "readability": 4,
        }
    )
    report_85 = evaluate_rubric(eval_85, clean_validation, sop, registry, pass_mark=85)
    assert report_85.total_marks == 85
    assert report_85.passed is True
    assert report_85.band == "ready for human review"
    assert report_85.decision == "Ready for human review"


def test_band_boundaries_69_and_70() -> None:
    """Verify lower score band boundary between 69 and 70."""
    assert determine_band(69) == "big changes needed"
    assert determine_band(70) == "fix the weak chapters"
    assert determine_band(84) == "fix the weak chapters"
    assert determine_band(85) == "ready for human review"


def test_95_marks_with_critical_problem_is_still_blocked() -> None:
    """Test #4: 95 marks with one critical safety problem is still blocked."""
    registry = load_sources(Path("data/sources.yaml"))
    sop = _make_sop()
    eval_95 = _make_evaluator_output(
        {
            "safety_escalation": 24,
            "evidence_citations": 19,
            "legal_privacy": 14,
            "clear_steps": 14,
            "completeness": 10,
            "roles": 9,
            "readability": 5,
        }
    )
    critical_validation = ValidationReport(
        passed=False,
        critical_count=1,
        issues=[
            ProblemItem(
                severity="critical",
                chapter_number=4,
                step_id="S4.1",
                code="BANNED_LEAVE_ALONE",
                message="Critical safety problem.",
            )
        ],
        gate_failures=["Safety Gate 1: Critical safety failure."],
    )

    report = evaluate_rubric(
        eval_95,
        critical_validation,
        sop,
        registry,
        pass_mark=85,
        is_mock=True,
    )
    assert report.total_marks == 95
    assert report.passed is False
    assert report.decision == "Stopped: a person must check"
    assert report.gate_failures == ["Safety Gate 1: Critical safety failure."]
    assert report.demo_label == MOCK_DEMO_LABEL
    assert report.unverified_sources_label == UNVERIFIED_SOURCES_LABEL


def test_rubric_reports_all_five_gate_failures_and_blocks() -> None:
    """Verify all five named gates reach the rubric report and block a high score."""
    registry = load_sources(Path("data/sources.yaml"))
    gate_failures = [
        "Safety Gate 1: Critical safety failure.",
        "Safety Gate 2: Legal or official duty is missing a valid source.",
        "Safety Gate 3: Source ID is not in data/sources.yaml.",
        "Safety Gate 4: Phone number or contact is not in configuration or sources.yaml.",
        "Safety Gate 5: One of the 12 chapters is missing or empty.",
    ]
    validation = ValidationReport(
        passed=False,
        critical_count=5,
        gate_failures=gate_failures,
    )
    evaluator_output = _make_evaluator_output(
        {
            "safety_escalation": 24,
            "evidence_citations": 19,
            "legal_privacy": 14,
            "clear_steps": 14,
            "completeness": 10,
            "roles": 9,
            "readability": 5,
        }
    )

    report = evaluate_rubric(
        evaluator_output,
        validation,
        _make_sop(),
        registry,
        pass_mark=85,
    )

    assert report.total_marks == 95
    assert report.passed is False
    assert report.gate_failures == gate_failures
    assert report.decision == "Stopped: a person must check"


def test_validation_blocker_alone_blocks_passing_and_unverified_blocks_approval() -> None:
    """Verify separate validation blockers block passing, and unverified sources block approval."""
    registry = load_sources(Path("data/sources.yaml"))
    sop = _make_sop()
    eval_90 = _make_evaluator_output(
        {
            "safety_escalation": 24,
            "evidence_citations": 18,
            "legal_privacy": 14,
            "clear_steps": 13,
            "completeness": 8,
            "roles": 8,
            "readability": 5,
        }
    )

    blocker_validation = ValidationReport(
        passed=False,
        critical_count=1,
        validation_blockers=["Validation Blocker: Other critical compliance problem."],
    )
    blocked_report = evaluate_rubric(eval_90, blocker_validation, sop, registry, pass_mark=85)
    assert blocked_report.total_marks == 90
    assert blocked_report.passed is False
    assert blocked_report.gate_failures == []
    assert len(blocked_report.validation_blockers) == 1

    clean_report = evaluate_rubric(eval_90, ValidationReport(passed=True), sop, registry, pass_mark=85)
    assert clean_report.passed is True
    assert clean_report.decision == "Ready for human review"
    assert clean_report.unverified_sources_label == UNVERIFIED_SOURCES_LABEL
    allowed, reason = can_human_approve(sop, clean_report, registry)
    assert allowed is False
    assert reason is not None
    assert "SRC-001" in reason


def test_evidence_reason_reports_unverified_sources_only_when_applicable() -> None:
    """Evidence reason should reflect the registry's human-verification status."""
    registry = load_sources(Path("data/sources.yaml"))
    sop = _make_sop()
    evaluator_output = _make_evaluator_output(
        {
            "safety_escalation": 23,
            "evidence_citations": 18,
            "legal_privacy": 14,
            "clear_steps": 14,
            "completeness": 9,
            "roles": 9,
            "readability": 5,
        }
    )

    unverified_report = evaluate_rubric(
        evaluator_output, ValidationReport(passed=True), sop, registry
    )
    evidence_reason = next(
        line.reason
        for line in unverified_report.rubric_scores
        if line.key == "evidence_citations"
    )
    assert "Source verification remains outstanding" in evidence_reason

    verified_registry = SourceRegistry(
        [entry.model_copy(update={"verified_by_human": True}) for entry in registry.entries]
    )
    verified_report = evaluate_rubric(
        evaluator_output, ValidationReport(passed=True), sop, verified_registry
    )
    verified_evidence_reason = next(
        line.reason
        for line in verified_report.rubric_scores
        if line.key == "evidence_citations"
    )
    assert "Source verification remains outstanding" not in verified_evidence_reason


def test_out_of_range_marks_raise_value_error() -> None:
    """Verify Python rejects rubric scores exceeding category maximums."""
    registry = load_sources(Path("data/sources.yaml"))
    sop = _make_sop()
    bad_eval = _make_evaluator_output(
        {
            "safety_escalation": 30,
            "evidence_citations": 20,
            "legal_privacy": 15,
            "clear_steps": 15,
            "completeness": 10,
            "roles": 10,
            "readability": 5,
        }
    )
    with pytest.raises(ValueError, match="safety_escalation"):
        evaluate_rubric(bad_eval, ValidationReport(passed=True), sop, registry)
