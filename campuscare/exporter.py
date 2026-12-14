"""Export SOP outputs to Markdown, JSON, and ReportLab PDF."""

import json
import re
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from campuscare.errors import PipelineError
from campuscare.evidence import SourceRegistry
from campuscare.models import (
    AuditEntry,
    CitationRegistryEntry,
    CollegeConfig,
    EvaluationReport,
    FailureReport,
    RunStatus,
    SourceEntry,
    SOPDocument,
    ValidationReport,
)
from campuscare.rubric import MOCK_DEMO_LABEL, UNVERIFIED_SOURCES_LABEL
from campuscare.validators import build_placeholder_map, resolve_sop_placeholders

GOOD_PRACTICE_LABEL = "Good practice suggestion"
PENDING_CONTACT_LABEL = "Unavailable — source verification pending"


def _source_title_for_export(source: SourceEntry, registry: SourceRegistry) -> str:
    if registry.get_verified_phone(source.id) or not source.phone:
        return source.title
    return source.title.replace(
        source.phone, "contact number withheld pending human verification"
    )


def sanitize_sop_for_export(
    sop: SOPDocument, config: CollegeConfig, registry: SourceRegistry
) -> SOPDocument:
    """Redact unverified registry phone values from generated SOP text."""
    config_phone_digits = {
        re.sub(r"\D", "", contact.phone)
        for contact in (
            config.contacts.counsellor,
            config.contacts.medical_officer,
            config.contacts.hostel_warden,
            config.contacts.security,
            config.contacts.dean,
            config.contacts.nearest_hospital,
        )
    }
    patterns: list[re.Pattern[str]] = []
    for source in registry.entries:
        if not source.phone or registry.get_verified_phone(source.id):
            continue
        digits = re.sub(r"\D", "", source.phone)
        if not digits or digits in config_phone_digits:
            continue
        separated_digits = r"[\s().-]*".join(re.escape(digit) for digit in digits)
        patterns.append(re.compile(rf"(?<!\d)\+?{separated_digits}(?!\d)"))

    if not patterns:
        return sop

    def redact(text: str) -> str:
        for pattern in patterns:
            text = pattern.sub(
                "[contact number withheld pending human verification]", text
            )
        return text

    chapters = [
        chapter.model_copy(
            update={
                "purpose": redact(chapter.purpose),
                "warnings": [redact(warning) for warning in chapter.warnings],
                "steps": [
                    step.model_copy(update={"text": redact(step.text)})
                    for step in chapter.steps
                ],
            }
        )
        for chapter in sop.chapters
    ]
    return sop.model_copy(update={"chapters": chapters})


def build_citation_registry(
    sop: SOPDocument, registry: SourceRegistry
) -> list[CitationRegistryEntry]:
    """Build citation summary entries mapping each cited source to SOP chapters."""
    chapters_by_source: dict[str, set[int]] = {}
    for chapter in sop.chapters:
        for step in chapter.steps:
            for source_id in step.source_ids:
                chapters_by_source.setdefault(source_id, set()).add(chapter.number)

    entries: list[CitationRegistryEntry] = []
    for source_id in sorted(chapters_by_source.keys()):
        chapter_list = sorted(chapters_by_source[source_id])
        if registry.has_source(source_id):
            src = registry.get_source(source_id)
            entries.append(
                CitationRegistryEntry(
                    source_id=src.id,
                    title=_source_title_for_export(src, registry),
                    authority=src.authority,
                    url=src.url,
                    status=src.status,
                    verified_by_human=src.verified_by_human,
                    cited_in_chapters=chapter_list,
                )
            )
        else:
            entries.append(
                CitationRegistryEntry(
                    source_id=source_id,
                    title="Unknown source",
                    authority="Unknown",
                    url="",
                    status="unknown",
                    verified_by_human=False,
                    cited_in_chapters=chapter_list,
                )
            )
    return entries


def render_sop_markdown(
    sop: SOPDocument,
    config: CollegeConfig,
    registry: SourceRegistry,
    evaluation: EvaluationReport | None = None,
) -> str:
    """Render a deterministic Markdown version of the 12-chapter SOP."""
    safe_sop = sanitize_sop_for_export(sop, config, registry)
    resolved = resolve_sop_placeholders(safe_sop, config, registry)
    source_phones = build_placeholder_map(config, registry)
    lines: list[str] = [
        f"# Mental Wellness Crisis Response SOP — {resolved.college_name}",
        "",
        f"- **Location:** {resolved.city}, {resolved.state}",
        f"- **Hostel Facility:** {'Yes' if resolved.has_hostel else 'No'}",
        "- **Status:** Draft for human review",
    ]
    if resolved.unverified_sources or (
        evaluation is not None and evaluation.unverified_sources_label
    ):
        lines.append(f"- **Notice:** {UNVERIFIED_SOURCES_LABEL}")
    if resolved.generated_with_mock or (evaluation is not None and evaluation.is_mock):
        lines.append(f"- **Mode:** {MOCK_DEMO_LABEL}")

    lines.extend(["", "## Table of Contents", ""])
    for chapter in sorted(resolved.chapters, key=lambda c: c.number):
        lines.append(f"{chapter.number}. {chapter.title}")

    for chapter in sorted(resolved.chapters, key=lambda c: c.number):
        lines.extend(
            [
                "",
                f"## Chapter {chapter.number}: {chapter.title}",
                "",
                f"**Purpose:** {chapter.purpose}",
                "",
            ]
        )
        if chapter.warnings:
            lines.append("**Warnings:**")
            for warning in chapter.warnings:
                lines.append(f"- {warning}")
            lines.append("")
        lines.append("**Steps:**")
        for step in chapter.steps:
            if step.is_recommendation:
                tag = GOOD_PRACTICE_LABEL
            elif not step.source_ids:
                tag = "Human source verification required"
            else:
                tag = f"Sources: {', '.join(step.source_ids)}"
            lines.append(
                f"- **[{step.id}]** ({step.owner_role} | {step.time_limit} | {tag}) {step.text}"
            )

    lines.extend(
        [
            "",
            "## Contacts Directory",
            "",
            f"- **{config.contacts.counsellor.role}:** {config.contacts.counsellor.phone} ({config.contacts.counsellor.hours})",
            f"- **{config.contacts.medical_officer.role}:** {config.contacts.medical_officer.phone} ({config.contacts.medical_officer.hours})",
            f"- **{config.contacts.hostel_warden.role}:** {config.contacts.hostel_warden.phone} ({config.contacts.hostel_warden.hours})",
            f"- **{config.contacts.security.role}:** {config.contacts.security.phone} ({config.contacts.security.hours})",
            f"- **{config.contacts.dean.role}:** {config.contacts.dean.phone} ({config.contacts.dean.hours})",
            f"- **{config.contacts.nearest_hospital.name}:** {config.contacts.nearest_hospital.phone}",
        ]
    )
    for sid in config.national_contacts:
        if registry.has_source(sid):
            src = registry.get_source(sid)
            phone = source_phones.get(f"national:{sid}")
            label = _source_title_for_export(src, registry)
            lines.append(
                f"- **{label} ({src.id}):** {phone or PENDING_CONTACT_LABEL}"
            )

    lines.extend(["", "## Source List", ""])
    for src in registry.entries:
        verified_label = "checked" if src.verified_by_human else "not checked"
        lines.append(
            f"- **{src.id}**: {src.authority}, "
            f"*{_source_title_for_export(src, registry)}* "
            f"({src.status}, {verified_label}) — {src.url}"
        )

    lines.extend(
        [
            "",
            "## Human Review Sign-Off",
            "",
            "| Reviewer Name | Role | Decision (Approve / Reject) | Date | Signature |",
            "| --- | --- | --- | --- | --- |",
            "| | | | | |",
            "",
        ]
    )
    return "\n".join(lines)


def _escape_pdf_text(text: str) -> str:
    """Escape XML-sensitive characters for ReportLab Paragraph markup."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def export_pdf(
    output_path: Path,
    sop: SOPDocument,
    config: CollegeConfig,
    registry: SourceRegistry,
    evaluation: EvaluationReport | None = None,
) -> Path:
    """Generate crisis_response_sop.pdf using ReportLab."""
    safe_sop = sanitize_sop_for_export(sop, config, registry)
    resolved = resolve_sop_placeholders(safe_sop, config, registry)
    source_phones = build_placeholder_map(config, registry)
    styles = getSampleStyleSheet()
    title_style = styles["Title"]
    heading_style = styles["Heading1"]
    sub_style = styles["Heading2"]
    body_style = styles["BodyText"]
    banner_style = ParagraphStyle(
        "DraftBanner",
        parent=body_style,
        textColor=colors.HexColor("#8a4b00"),
        backColor=colors.HexColor("#fff6e5"),
        borderPadding=6,
        spaceAfter=8,
    )

    story: list[Any] = []
    story.append(Paragraph("Mental Wellness Crisis Response SOP", title_style))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(_escape_pdf_text(resolved.college_name), heading_style))
    story.append(
        Paragraph(
            _escape_pdf_text(f"{resolved.city}, {resolved.state}"),
            body_style,
        )
    )
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph("<b>Status:</b> Draft for human review", banner_style))

    has_unverified = resolved.unverified_sources or (
        evaluation is not None and evaluation.unverified_sources_label is not None
    )
    if has_unverified:
        story.append(Paragraph(_escape_pdf_text(UNVERIFIED_SOURCES_LABEL), banner_style))
    if resolved.generated_with_mock or (evaluation is not None and evaluation.is_mock):
        story.append(Paragraph(_escape_pdf_text(MOCK_DEMO_LABEL), body_style))

    story.append(PageBreak())
    story.append(Paragraph("Contents", heading_style))
    story.append(Spacer(1, 3 * mm))
    for chapter in sorted(resolved.chapters, key=lambda c: c.number):
        story.append(
            Paragraph(
                _escape_pdf_text(f"{chapter.number}. {chapter.title}"),
                body_style,
            )
        )
    story.append(PageBreak())

    for chapter in sorted(resolved.chapters, key=lambda c: c.number):
        story.append(
            Paragraph(
                _escape_pdf_text(f"Chapter {chapter.number}: {chapter.title}"),
                heading_style,
            )
        )
        story.append(
            Paragraph(
                f"<b>Purpose:</b> {_escape_pdf_text(chapter.purpose)}",
                body_style,
            )
        )
        story.append(Spacer(1, 2 * mm))
        if chapter.warnings:
            story.append(Paragraph("Warnings", sub_style))
            for warning in chapter.warnings:
                story.append(Paragraph(f"- {_escape_pdf_text(warning)}", body_style))
            story.append(Spacer(1, 2 * mm))
        story.append(Paragraph("Steps", sub_style))
        for step in chapter.steps:
            if step.is_recommendation:
                tag = GOOD_PRACTICE_LABEL
            elif not step.source_ids:
                tag = "Human source verification required"
            else:
                tag = f"Sources: {', '.join(step.source_ids)}"
            step_line = (
                f"<b>[{_escape_pdf_text(step.id)}]</b> "
                f"({_escape_pdf_text(step.owner_role)} | {_escape_pdf_text(step.time_limit)} | "
                f"{_escape_pdf_text(tag)}) {_escape_pdf_text(step.text)}"
            )
            story.append(Paragraph(step_line, body_style))
            story.append(Spacer(1, 1.5 * mm))
        story.append(Spacer(1, 4 * mm))

    story.append(PageBreak())
    story.append(Paragraph("Contacts Directory", heading_style))
    story.append(Spacer(1, 3 * mm))
    contact_rows = [
        ["Role / Service", "Phone", "Hours"],
        [config.contacts.counsellor.role, config.contacts.counsellor.phone, config.contacts.counsellor.hours],
        [config.contacts.medical_officer.role, config.contacts.medical_officer.phone, config.contacts.medical_officer.hours],
        [config.contacts.hostel_warden.role, config.contacts.hostel_warden.phone, config.contacts.hostel_warden.hours],
        [config.contacts.security.role, config.contacts.security.phone, config.contacts.security.hours],
        [config.contacts.dean.role, config.contacts.dean.phone, config.contacts.dean.hours],
        [config.contacts.nearest_hospital.name, config.contacts.nearest_hospital.phone, "Emergency"],
    ]
    for sid in config.national_contacts:
        if registry.has_source(sid):
            src = registry.get_source(sid)
            phone = source_phones.get(f"national:{sid}")
            contact_rows.append(
                [
                    f"{_source_title_for_export(src, registry)} ({src.id})",
                    phone or PENDING_CONTACT_LABEL,
                    "24x7",
                ]
            )

    contacts_table = Table(contact_rows, colWidths=[75 * mm, 45 * mm, 45 * mm])
    contacts_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
            ]
        )
    )
    story.append(contacts_table)

    story.append(Spacer(1, 8 * mm))
    story.append(Paragraph("Source List", heading_style))
    story.append(Spacer(1, 3 * mm))
    for src in registry.entries:
        checked = "checked" if src.verified_by_human else "not checked"
        story.append(
            Paragraph(
                _escape_pdf_text(
                    f"{src.id}: {src.authority} — {_source_title_for_export(src, registry)} "
                    f"({src.status}, {checked}) | {src.url}"
                ),
                body_style,
            )
        )
        story.append(Spacer(1, 1 * mm))

    story.append(Spacer(1, 8 * mm))
    story.append(Paragraph("Human Review Sign-Off Table", heading_style))
    story.append(Spacer(1, 3 * mm))
    signoff_table = Table(
        [
            ["Reviewer Name", "Role", "Decision", "Date", "Signature"],
            ["", "", "", "", ""],
            ["", "", "", "", ""],
        ],
        colWidths=[38 * mm, 32 * mm, 32 * mm, 28 * mm, 35 * mm],
    )
    signoff_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ROWHEIGHT", (0, 1), (-1, -1), 12 * mm),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
            ]
        )
    )
    story.append(signoff_table)

    doc = SimpleDocTemplate(str(output_path), pagesize=A4)
    doc.build(story)
    return output_path


def _write_json(path: Path, payload: Any) -> Path:
    """Serialize data cleanly to formatted UTF-8 JSON."""
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def export_run_outputs(
    *,
    output_dir: Path,
    sop: SOPDocument,
    config: CollegeConfig,
    registry: SourceRegistry,
    validation: ValidationReport,
    evaluation: EvaluationReport,
    audit_entries: list[AuditEntry],
    status: RunStatus,
    failure_report: FailureReport | None = None,
) -> tuple[dict[str, Path], str | None]:
    """Write all Markdown, JSON, and PDF outputs; preserve other files if PDF fails."""
    output_dir.mkdir(parents=True, exist_ok=True)
    resolved_sop = resolve_sop_placeholders(
        sanitize_sop_for_export(sop, config, registry), config, registry
    )
    written: dict[str, Path] = {}

    written["sop.md"] = output_dir / "sop.md"
    written["sop.md"].write_text(
        render_sop_markdown(resolved_sop, config, registry, evaluation),
        encoding="utf-8",
    )

    written["sop.json"] = _write_json(output_dir / "sop.json", resolved_sop.model_dump())
    written["evaluation_report.json"] = _write_json(
        output_dir / "evaluation_report.json", evaluation.model_dump()
    )
    written["validation_report.json"] = _write_json(
        output_dir / "validation_report.json", validation.model_dump()
    )
    citations = build_citation_registry(resolved_sop, registry)
    written["citation_registry.json"] = _write_json(
        output_dir / "citation_registry.json",
        [entry.model_dump() for entry in citations],
    )
    written["audit_log.json"] = _write_json(
        output_dir / "audit_log.json",
        [entry.model_dump() for entry in audit_entries],
    )
    written["status.json"] = _write_json(output_dir / "status.json", status.model_dump())

    if failure_report is not None:
        written["failure_report.json"] = _write_json(
            output_dir / "failure_report.json", failure_report.model_dump()
        )

    pdf_error: str | None = None
    pdf_path = output_dir / "crisis_response_sop.pdf"
    try:
        export_pdf(pdf_path, resolved_sop, config, registry, evaluation)
        written["crisis_response_sop.pdf"] = pdf_path
    except Exception as exc:  # noqa: BLE001
        pdf_error = f"PDF generation failed while other files were preserved: {exc}"
        if pdf_path.exists():
            pdf_path.unlink(missing_ok=True)

    return written, pdf_error


def export_single_format(
    *,
    sop: SOPDocument,
    config: CollegeConfig,
    registry: SourceRegistry,
    output_dir: Path,
    fmt: str,
) -> Path:
    """Export a single requested format ('pdf', 'md', or 'json') for CLI export."""
    output_dir.mkdir(parents=True, exist_ok=True)
    resolved_sop = resolve_sop_placeholders(
        sanitize_sop_for_export(sop, config, registry), config, registry
    )
    fmt_clean = fmt.lower().strip()
    if fmt_clean == "md":
        target = output_dir / "sop.md"
        target.write_text(
            render_sop_markdown(resolved_sop, config, registry), encoding="utf-8"
        )
        return target
    if fmt_clean == "json":
        return _write_json(output_dir / "sop.json", resolved_sop.model_dump())
    if fmt_clean == "pdf":
        target = output_dir / "crisis_response_sop.pdf"
        try:
            return export_pdf(target, resolved_sop, config, registry)
        except Exception as exc:  # noqa: BLE001
            raise PipelineError(
                code="PDF_EXPORT_FAILED",
                message=f"Could not generate PDF: {exc}",
                fix="Verify ReportLab is installed and output directory is writable.",
            ) from exc
    raise PipelineError(
        code="UNSUPPORTED_EXPORT_FORMAT",
        message=f"Unsupported export format '{fmt}'.",
        fix="Use one of: pdf, md, json.",
    )
