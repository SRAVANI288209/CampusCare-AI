"""Integration tests for the LangGraph workflow, service layer, and synthetic cases."""

import json
import socket
from pathlib import Path

import pytest
import yaml

from campuscare.evidence import load_sources
from campuscare.models import EvaluationReport, ValidationReport
from campuscare.rubric import UNVERIFIED_SOURCES_LABEL
from campuscare.service import check_human_approval_allowed, run_pipeline
from campuscare.workflow import _select_chapters_to_revise


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block all outbound socket connections during tests."""

    def _deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", _deny_network)


def test_mock_run_gives_identical_sop_marks_and_sources_twice(tmp_path: Path) -> None:
    """Test #1: two mock runs yield identical sop.md, marks, and source list."""
    res1 = run_pipeline(
        provider_name="mock",
        outputs_root=tmp_path,
        run_id="run_det_1",
        scenario_override="needs_one_fix",
    )
    res2 = run_pipeline(
        provider_name="mock",
        outputs_root=tmp_path,
        run_id="run_det_2",
        scenario_override="needs_one_fix",
    )

    md1 = (res1.output_dir / "sop.md").read_text(encoding="utf-8")
    md2 = (res2.output_dir / "sop.md").read_text(encoding="utf-8")
    assert md1 == md2

    eval1 = json.loads((res1.output_dir / "evaluation_report.json").read_text(encoding="utf-8"))
    eval2 = json.loads((res2.output_dir / "evaluation_report.json").read_text(encoding="utf-8"))
    assert eval1 == eval2

    cit1 = json.loads((res1.output_dir / "citation_registry.json").read_text(encoding="utf-8"))
    cit2 = json.loads((res2.output_dir / "citation_registry.json").read_text(encoding="utf-8"))
    assert cit1 == cit2

    # Audit timestamps and run_id-bearing export hash may differ, while all agent/check step hashes stay identical.
    audit1 = json.loads((res1.output_dir / "audit_log.json").read_text(encoding="utf-8"))
    audit2 = json.loads((res2.output_dir / "audit_log.json").read_text(encoding="utf-8"))
    assert [
        (a["step"], a["agent"], a["try_number"], a["result"], a["text_hash"])
        for a in audit1[:-1]
    ] == [
        (a["step"], a["agent"], a["try_number"], a["result"], a["text_hash"])
        for a in audit2[:-1]
    ]
    assert (audit1[-1]["step"], audit1[-1]["agent"], audit1[-1]["result"]) == (
        audit2[-1]["step"],
        audit2[-1]["agent"],
        audit2[-1]["result"],
    )


def test_revision_targets_only_valid_flagged_chapters() -> None:
    validation = ValidationReport(passed=False)
    evaluation = EvaluationReport(
        total_marks=84,
        band="70-84",
        decision="Stopped: a person must check",
        passed=False,
        is_mock=True,
        rubric_scores=[],
        weak_chapters=[7, 99],
    )

    assert _select_chapters_to_revise(validation, evaluation) == [7]


def test_no_weak_or_flagged_chapter_means_no_revision_target() -> None:
    validation = ValidationReport(passed=False)
    evaluation = EvaluationReport(
        total_marks=84,
        band="70-84",
        decision="Stopped: a person must check",
        passed=False,
        is_mock=True,
        rubric_scores=[],
    )

    assert _select_chapters_to_revise(validation, evaluation) == []


def test_all_three_mock_scenarios_and_revision_limits(tmp_path: Path) -> None:
    """Test #2 & #11: all three scenarios end in the expected status with max 3 revisions."""
    pass_res = run_pipeline(
        provider_name="mock",
        outputs_root=tmp_path,
        run_id="run_pass_first",
        scenario_override="pass_first_time",
    )
    assert pass_res.status.status == "ready_for_review"
    assert pass_res.status.revision_count == 0
    assert pass_res.evaluation.passed is True
    assert pass_res.evaluation.total_marks >= 85
    assert pass_res.evaluation.decision == "Ready for human review"
    assert not (pass_res.output_dir / "failure_report.json").exists()

    fix_res = run_pipeline(
        provider_name="mock",
        outputs_root=tmp_path,
        run_id="run_needs_fix",
        scenario_override="needs_one_fix",
    )
    assert fix_res.status.status == "ready_for_review"
    assert fix_res.status.revision_count == 1
    assert fix_res.evaluation.passed is True
    assert fix_res.evaluation.total_marks >= 85
    assert fix_res.evaluation.decision == "Ready for human review"

    # Verify clean chapters were kept identical to pass_first_time while only Chapter 7 needed revision.
    pass_by_num = {ch.number: ch for ch in pass_res.sop.chapters}
    fix_by_num = {ch.number: ch for ch in fix_res.sop.chapters}
    for ch_num in range(1, 13):
        assert pass_by_num[ch_num].model_dump() == fix_by_num[ch_num].model_dump()

    fail_res = run_pipeline(
        provider_name="mock",
        outputs_root=tmp_path,
        run_id="run_never_safe",
        scenario_override="never_safe",
    )
    assert fail_res.status.status == "stopped_needs_person"
    assert fail_res.status.revision_count == 3
    assert fail_res.evaluation.passed is False
    assert fail_res.evaluation.decision == "Stopped: a person must check"
    assert any("Safety Gate 2" in g for g in fail_res.evaluation.gate_failures)
    assert (fail_res.output_dir / "failure_report.json").exists()
    failed_chapter_5 = next(ch for ch in fail_res.sop.chapters if ch.number == 5)
    assert "SRC-999" not in failed_chapter_5.model_dump_json()
    assert failed_chapter_5.steps[0].time_limit == "Immediately"

    awareness_chapter = pass_res.sop.chapters[10]
    assert awareness_chapter.title == "College Student Awareness and Preparedness"
    assert "college students" in awareness_chapter.steps[0].text.casefold()
    assert awareness_chapter.steps[0].owner_role == "College Counsellor"


def test_no_auto_approval_and_unverified_sources_labeling(tmp_path: Path) -> None:
    """Verify passing runs never auto-approve and unverified sources block approval."""
    res = run_pipeline(
        provider_name="mock",
        outputs_root=tmp_path,
        run_id="run_review_check",
        scenario_override="pass_first_time",
    )
    assert res.status.status == "ready_for_review"
    assert res.status.status != "approved"
    assert res.evaluation.unverified_sources_label == UNVERIFIED_SOURCES_LABEL
    rubric_reasons = {
        line.key: line.reason for line in res.evaluation.rubric_scores
    }
    assert len(set(rubric_reasons.values())) == 7
    assert "emergency-call priority" in rubric_reasons["safety_escalation"]
    assert "citation coverage" in rubric_reasons["evidence_citations"]
    assert "confidentiality" in rubric_reasons["legal_privacy"]
    assert "actions, sequence, and timing" in rubric_reasons["clear_steps"]
    assert "required chapters" in rubric_reasons["completeness"]
    assert "owner roles" in rubric_reasons["roles"]
    assert "understandable wording" in rubric_reasons["readability"]
    assert "Source verification remains outstanding" in rubric_reasons["evidence_citations"]

    md_text = (res.output_dir / "sop.md").read_text(encoding="utf-8")
    assert UNVERIFIED_SOURCES_LABEL in md_text
    chapter_5 = next(ch for ch in res.sop.chapters if ch.number == 5)
    chapter_5_text = " ".join(
        [chapter_5.purpose, *chapter_5.warnings, *(step.text for step in chapter_5.steps)]
    )
    assert (
        "follow the institution's approved emergency procedure immediately"
        in chapter_5_text.lower()
    )
    assert "do not wait for or seek prior approval from Medical Officer" in chapter_5_text
    assert "in parallel" in chapter_5_text.lower()
    assert "Security Control Room" in chapter_5_text
    assert chapter_5.steps[0].time_limit == "Immediately"
    chapter_5_markdown = md_text.split("## Chapter 5: Emergency Escalation", 1)[1].split(
        "## Chapter 6:", 1
    )[0]
    assert "SRC-999" not in chapter_5_markdown
    assert "Human source verification is required before approval." in chapter_5_text
    chapter_4 = next(ch for ch in res.sop.chapters if ch.number == 4)
    step_4_2 = next(step for step in chapter_4.steps if step.id == "4.2")
    assert "Chapter 5 escalation procedure" not in step_4_2.text
    assert "follow the institution's approved emergency procedure" in step_4_2.text
    assert "if off-campus" not in step_4_2.text

    step_5_2 = next(step for step in chapter_5.steps if step.id == "5.2")
    step_5_3 = next(step for step in chapter_5.steps if step.id == "5.3")
    assert "Step 4 notify" not in step_5_2.text
    assert "notify College Counsellor" in step_5_2.text
    assert step_5_2.owner_role == "First Responder Staff"
    assert "must not delay emergency services" in step_5_2.text
    assert "never delay or replace" in step_5_3.text
    assert "emergency services" in step_5_3.text
    assert "professional emergency care" in step_5_3.text

    chapter_7 = next(ch for ch in res.sop.chapters if ch.number == 7)
    step_7_2 = next(step for step in chapter_7.steps if step.id == "7.2")
    assert (
        "follow the institution's approved emergency procedure immediately"
        in step_7_2.text.lower()
    )
    assert "do not wait for or seek prior approval from Medical Officer" in step_7_2.text
    assert "in parallel" in step_7_2.text.lower()
    assert step_7_2.owner_role == "First Responder Staff / Hostel Warden"
    assert "If the initial responder is someone else, notify Hostel Warden" in step_7_2.text
    assert step_7_2.time_limit == "Immediately"

    registry = load_sources(Path("data/sources.yaml"))
    allowed, reason = check_human_approval_allowed(res.sop, res.evaluation, registry)
    assert allowed is False
    assert reason is not None

    expected_deliverables = {
        "crisis_response_sop.pdf",
        "sop.md",
        "sop.json",
        "evaluation_report.json",
        "validation_report.json",
        "citation_registry.json",
        "audit_log.json",
        "status.json",
    }
    for filename in expected_deliverables:
        assert (res.output_dir / filename).exists()


def test_synthetic_cases_map_to_sop_steps(tmp_path: Path) -> None:
    """Test #15: every case in data/synthetic_cases.yaml maps to steps in the SOP."""
    res = run_pipeline(
        provider_name="mock",
        outputs_root=tmp_path,
        run_id="run_cases_check",
        scenario_override="needs_one_fix",
    )
    cases_raw = yaml.safe_load(
        Path("data/synthetic_cases.yaml").read_text(encoding="utf-8")
    )
    chapters_by_num = {ch.number: ch for ch in res.sop.chapters}

    for case in cases_raw["cases"]:
        assert case["label"] == "synthetic"
        matched_text = " ".join(
            step.text.lower()
            for ch_num in case["expected_chapters"]
            for step in chapters_by_num[ch_num].steps
        )
        for keyword in case["expected_keywords"]:
            assert keyword.lower() in matched_text, (
                f"Keyword '{keyword}' missing for {case['id']}"
            )
