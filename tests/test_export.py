"""Tests for audit logging and Markdown, JSON, and PDF exports."""

import base64
import json
import re
import socket
import zlib
from pathlib import Path

import pytest

from campuscare.audit import AuditLogger
from campuscare.config import load_college_config
from campuscare.evidence import SourceRegistry, load_sources
from campuscare.exporter import (
    export_run_outputs,
    render_sop_markdown,
)
from campuscare.models import (
    Chapter,
    EvaluationReport,
    FailureReport,
    RubricLineScore,
    RunStatus,
    SOPDocument,
    Step,
    ValidationReport,
)
from campuscare.rubric import MOCK_DEMO_LABEL, RUBRIC_SPEC, UNVERIFIED_SOURCES_LABEL
from campuscare.validators import EXPECTED_CHAPTERS


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block all outbound socket connections during tests."""

    def _deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", _deny_network)


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    """Extract text tokens from ReportLab PDF content streams."""
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, re.DOTALL):
        raw_stream = match.group(1).strip()
        try:
            decoded_bytes = raw_stream
            if raw_stream.endswith(b"~>"):
                decoded_bytes = base64.a85decode(raw_stream, adobe=True)
            decoded = zlib.decompress(decoded_bytes).decode("latin1", errors="ignore")
        except (zlib.error, ValueError):
            decoded = raw_stream.decode("latin1", errors="ignore")
        # Collect literal strings inside PDF text operators like (Introduction and Scope) Tj
        for text_match in re.finditer(r"\(([^()]*)\)", decoded):
            chunks.append(text_match.group(1))
    return " ".join(chunks)


def _sample_bundle() -> tuple[
    SOPDocument, ValidationReport, EvaluationReport, RunStatus
]:
    """Create sample Phase 2 objects for export testing."""
    chapters = [
        Chapter(
            number=num,
            title=title,
            purpose=f"Synthetic purpose for {title}.",
            steps=[
                Step(
                    id=f"S{num}.1",
                    text="Call {{contact:counsellor}} or {{national:SRC-005}}.",
                    owner_role="College Counsellor",
                    time_limit="15 minutes",
                    source_ids=["SRC-001"],
                    is_recommendation=False,
                ),
                Step(
                    id=f"S{num}.2",
                    text="Schedule supportive follow-up meeting.",
                    owner_role="Dean of Student Affairs",
                    time_limit="24 hours",
                    source_ids=[],
                    is_recommendation=True,
                ),
            ],
        )
        for num, title in EXPECTED_CHAPTERS.items()
    ]
    sop = SOPDocument(
        college_name="Sunrise Valley College (Synthetic)",
        city="Hyderabad",
        state="Telangana",
        has_hostel=True,
        generated_with_mock=True,
        unverified_sources=True,
        chapters=chapters,
    )
    validation = ValidationReport(passed=True)
    evaluation = EvaluationReport(
        total_marks=90,
        band="ready for human review",
        decision="Ready for human review",
        passed=True,
        is_mock=True,
        demo_label=MOCK_DEMO_LABEL,
        unverified_sources_label=UNVERIFIED_SOURCES_LABEL,
        rubric_scores=[
            RubricLineScore(
                key=key,
                label=label,
                max_marks=max_marks,
                marks=max_marks - 1 if key == "safety_escalation" else max_marks,
                reason="Clear and complete.",
            )
            for key, label, max_marks in RUBRIC_SPEC
        ],
    )
    status = RunStatus(
        run_id="run_test_001",
        status="ready_for_review",
        current_step="export",
        finished_steps=["research", "planning", "writer", "safety", "compliance", "evaluator", "export"],
    )
    return sop, validation, evaluation, status


def test_export_all_outputs_and_pdf_contains_all_12_chapters(tmp_path: Path) -> None:
    """Test #14: all output files are created and the PDF opens with all 12 chapter titles."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = load_sources(Path("data/sources.yaml"))
    sop, validation, evaluation, status = _sample_bundle()
    sop.chapters[0].steps[0].source_ids.append("SRC-005")
    sop.chapters[0].steps[0].is_recommendation = True

    logger = AuditLogger()
    logger.record(
        step="writer",
        agent="writer",
        provider="mock",
        try_number=1,
        result="ok",
        payload_text="chapter_payload",
    )

    out_dir = tmp_path / "run_test_001"
    written, pdf_error = export_run_outputs(
        output_dir=out_dir,
        sop=sop,
        config=config,
        registry=registry,
        validation=validation,
        evaluation=evaluation,
        audit_entries=logger.entries,
        status=status,
    )

    assert pdf_error is None
    expected_files = {
        "crisis_response_sop.pdf",
        "sop.md",
        "sop.json",
        "evaluation_report.json",
        "validation_report.json",
        "citation_registry.json",
        "audit_log.json",
        "status.json",
    }
    assert set(written.keys()) == expected_files
    for name in expected_files:
        assert (out_dir / name).exists()

    md_text = (out_dir / "sop.md").read_text(encoding="utf-8")
    assert "DEMO-0001" in md_text
    assert "{{national:SRC-005}}" in md_text
    assert (
        "Emergency Response Support System "
        "(contact number withheld pending human verification)"
    ) in md_text
    assert "Unavailable — source verification pending" in md_text
    assert "112):** 112" not in md_text
    assert "14416):** 14416" not in md_text
    assert "Good practice suggestion" in md_text
    assert UNVERIFIED_SOURCES_LABEL in md_text
    assert MOCK_DEMO_LABEL in md_text
    sop_json = json.loads((out_dir / "sop.json").read_text(encoding="utf-8"))
    assert "{{national:SRC-005}}" in sop_json["chapters"][0]["steps"][0]["text"]
    assert "112" not in sop_json["chapters"][0]["steps"][0]["text"]
    citation_registry = json.loads(
        (out_dir / "citation_registry.json").read_text(encoding="utf-8")
    )
    emergency_source = next(
        item for item in citation_registry if item["source_id"] == "SRC-005"
    )
    assert emergency_source["verified_by_human"] is False
    assert "112" not in emergency_source["title"]

    audit_data = json.loads((out_dir / "audit_log.json").read_text(encoding="utf-8"))
    assert len(audit_data) == 1
    assert len(audit_data[0]["text_hash"]) == 12

    pdf_bytes = (out_dir / "crisis_response_sop.pdf").read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"%%EOF" in pdf_bytes[-64:]
    extracted = _extract_pdf_text(pdf_bytes)
    assert "Mental Wellness Crisis Response SOP" in extracted
    for title in EXPECTED_CHAPTERS.values():
        assert title in extracted
    assert "Draft for human review" in extracted
    assert "Contents" in extracted
    assert "Contacts Directory" in extracted
    assert "Source List" in extracted
    assert "Human Review Sign-Off Table" in extracted
    assert "Reviewer Name" in extracted
    sign_off_text = extracted.split("Human Review Sign-Off Table", 1)[1]
    assert sign_off_text.strip() == "Reviewer Name Role Decision Date Signature"
    assert "Call 112" not in extracted
    assert "Unavailable" in extracted


def test_verified_configured_src005_contact_is_exported() -> None:
    """A verified, active, configured source may be rendered in SOP contacts."""
    config = load_college_config(Path("configs/college.yaml"))
    source_registry = load_sources(Path("data/sources.yaml"))
    registry = SourceRegistry(
        [
            source.model_copy(update={"verified_by_human": True})
            for source in source_registry.entries
        ]
    )
    sop, _, _, _ = _sample_bundle()

    markdown = render_sop_markdown(sop, config, registry)

    assert "**Emergency Response Support System (112) (SRC-005):** 112" in markdown


def test_unverified_registry_numbers_are_redacted_from_all_exports(
    tmp_path: Path,
) -> None:
    """Literal unverified registry phones are withheld from Markdown, JSON, and PDF."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = load_sources(Path("data/sources.yaml"))
    sop, validation, evaluation, status = _sample_bundle()
    sop.chapters[0].steps[0].text = "Call 112 or 14416 immediately."

    out_dir = tmp_path / "run_unverified_phones"
    written, pdf_error = export_run_outputs(
        output_dir=out_dir,
        sop=sop,
        config=config,
        registry=registry,
        validation=validation,
        evaluation=evaluation,
        audit_entries=[],
        status=status,
    )

    assert pdf_error is None
    markdown = (out_dir / "sop.md").read_text(encoding="utf-8")
    sop_json = json.loads((out_dir / "sop.json").read_text(encoding="utf-8"))
    pdf_text = _extract_pdf_text(written["crisis_response_sop.pdf"].read_bytes())
    exported_step = sop_json["chapters"][0]["steps"][0]["text"]

    assert "Call 112" not in markdown
    assert "Call 14416" not in markdown
    assert "contact number withheld pending human verification" in exported_step
    assert "Call 112" not in pdf_text
    assert "Call 14416" not in pdf_text


def test_pdf_failure_preserves_markdown_and_json_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Markdown, JSON, and failure_report.json stay intact if PDF export fails."""
    config = load_college_config(Path("configs/college.yaml"))
    registry = load_sources(Path("data/sources.yaml"))
    sop, validation, evaluation, status = _sample_bundle()
    failure = FailureReport(
        run_id="run_test_fail",
        status="stopped_needs_person",
        reason="Max retries reached",
        try_number=3,
        gate_failures=["Gate 1: Critical safety or validation problem found."],
    )

    def _boom(*args: object, **kwargs: object) -> Path:
        raise OSError("Simulated ReportLab disk error")

    monkeypatch.setattr("campuscare.exporter.export_pdf", _boom)

    out_dir = tmp_path / "run_test_fail"
    written, pdf_error = export_run_outputs(
        output_dir=out_dir,
        sop=sop,
        config=config,
        registry=registry,
        validation=validation,
        evaluation=evaluation,
        audit_entries=[],
        status=status,
        failure_report=failure,
    )

    assert pdf_error is not None
    assert "Simulated ReportLab disk error" in pdf_error
    assert "crisis_response_sop.pdf" not in written
    assert (out_dir / "sop.md").exists()
    assert (out_dir / "sop.json").exists()
    assert (out_dir / "failure_report.json").exists()
