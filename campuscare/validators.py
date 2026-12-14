"""Deterministic code validators and placeholder resolution for SOP documents."""

import re

from campuscare.evidence import SourceRegistry
from campuscare.models import (
    Chapter,
    CollegeConfig,
    ProblemItem,
    SOPDocument,
    Step,
    ValidationReport,
)

EXPECTED_CHAPTERS: dict[int, str] = {
    1: "Introduction and Scope",
    2: "Roles and Responsibilities",
    3: "Recognising Mental Distress",
    4: "Initial Crisis Response",
    5: "Emergency Escalation",
    6: "Professional Referral",
    7: "Hostel and After-Hours Response",
    8: "Privacy and Confidentiality",
    9: "Incident Documentation",
    10: "Post-Crisis Support",
    11: "College Student Awareness and Preparedness",
    12: "Review and Approval",
}

PLACEHOLDER_PATTERN = re.compile(r"\{\{([a-zA-Z0-9_:-]+)\}\}")

# Detect DEMO-* numbers, international +91/... phone strings, 7-15 digit phone numbers,
# or short 3-5 digit numbers directly preceded by a phone/call cue (not durations/counts).
DEMO_PHONE_PATTERN = re.compile(r"\bDEMO-\d+\b", re.IGNORECASE)
INTL_PHONE_PATTERN = re.compile(r"(?<!\w)\+\d{1,3}(?:[\s-]?\d){6,14}\b")
LONG_PHONE_PATTERN = re.compile(r"(?<!\d)(?:\d[\s-]?){7,15}(?<!\d)")
SHORT_PHONE_CUE_PATTERN = re.compile(
    r"\b(?:call|dial|phone|helpline|hotline|tel|contact|number)\b"
    r"[\s:=#-]{1,6}(\d{3,5})\b"
    r"(?!\s*(?:minutes?|hours?|days?|weeks?|months?|years?|students?|people|%|percent))",
    re.IGNORECASE,
)

BANNED_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "BANNED_SELF_HARM_METHOD",
        re.compile(
            r"\b(?:how to (?:hang|cut|overdose|poison|jump|end (?:your|their) life)"
            r"|method(?:s)? of (?:self-harm|suicide)|lethal dose|step-by-step self-harm)\b",
            re.IGNORECASE,
        ),
        "SOP text must never describe methods of self-harm or suicide.",
    ),
    (
        "BANNED_FULL_SECRECY",
        re.compile(
            r"\b(?:promise (?:full|complete|absolute|total) secrecy"
            r"|keep (?:everything|it) completely secret|never tell anyone|guarantee total secrecy)\b",
            re.IGNORECASE,
        ),
        "SOP text must never promise full secrecy.",
    ),
    (
        "BANNED_DIAGNOSIS_INSTRUCTION",
        re.compile(
            r"\b(?:staff (?:must|should|will) diagnose|diagnose (?:the )?(?:student|patient|disorder|illness)"
            r"|make a medical diagnosis|prescribe medication)\b",
            re.IGNORECASE,
        ),
        "SOP text must never tell staff to diagnose or make medical decisions.",
    ),
    (
        "BANNED_LEAVE_ALONE",
        re.compile(
            r"\b(?:leave (?:the )?(?:person|student) alone(?: in immediate danger)?"
            r"|leave them unattended during (?:a )?crisis)\b",
            re.IGNORECASE,
        ),
        "SOP text must never tell staff to leave a person in immediate danger alone.",
    ),
]

PROHIBITION_CLAUSE_PATTERN = re.compile(
    r"\b(?:never|do not|must not|must never|shall not|cannot)\b",
    re.IGNORECASE,
)


def _is_banned_match(code: str, pattern: re.Pattern[str], text: str) -> bool:
    """Return True if text contains a banned instruction (ignoring explicit prohibitions)."""
    for match in pattern.finditer(text):
        matched_lower = match.group(0).lower()
        if code == "BANNED_SELF_HARM_METHOD" and (
            "how to " in matched_lower
            or "lethal dose" in matched_lower
            or "step-by-step" in matched_lower
        ):
            return True
        prefix = text[: match.start()]
        clause = re.split(r"[.;!\n]", prefix)[-1]
        if PROHIBITION_CLAUSE_PATTERN.search(clause):
            continue
        return True
    return False


def build_placeholder_map(
    config: CollegeConfig, registry: SourceRegistry
) -> dict[str, str]:
    """Build the allowed placeholder-to-value lookup map from config and sources."""
    mapping: dict[str, str] = {
        "contact:counsellor": config.contacts.counsellor.phone,
        "contact:medical_officer": config.contacts.medical_officer.phone,
        "contact:hostel_warden": config.contacts.hostel_warden.phone,
        "contact:security": config.contacts.security.phone,
        "contact:dean": config.contacts.dean.phone,
        "contact:nearest_hospital": config.contacts.nearest_hospital.phone,
    }
    for source_id in config.national_contacts:
        if registry.has_source(source_id):
            phone = registry.get_verified_phone(source_id)
            if phone:
                mapping[f"national:{source_id}"] = phone
                mapping[f"contact:{source_id}"] = phone
    for entry in registry.entries:
        phone = registry.get_verified_phone(entry.id)
        if phone:
            mapping.setdefault(f"source:{entry.id}", phone)
    return mapping


def get_allowed_phones(config: CollegeConfig, registry: SourceRegistry) -> set[str]:
    """Return normalized and raw phone numbers permitted from config and sources."""
    raw_values = [
        config.contacts.counsellor.phone,
        config.contacts.medical_officer.phone,
        config.contacts.hostel_warden.phone,
        config.contacts.security.phone,
        config.contacts.dean.phone,
        config.contacts.nearest_hospital.phone,
    ]
    for entry in registry.entries:
        phone = registry.get_verified_phone(entry.id)
        if phone:
            raw_values.append(phone)

    allowed: set[str] = set()
    for val in raw_values:
        cleaned = val.strip()
        allowed.add(cleaned.upper())
        digits = re.sub(r"\D", "", cleaned)
        if digits:
            allowed.add(digits)
    return allowed


def _normalize_phone_candidate(candidate: str) -> str:
    """Normalize a detected phone candidate for comparison against allowed phones."""
    upper = candidate.strip().upper()
    if upper.startswith("DEMO-"):
        return upper
    digits = re.sub(r"\D", "", upper)
    return digits if digits else upper


def extract_phone_candidates(text: str) -> list[str]:
    """Extract phone-like strings from text while avoiding dates, years, and counts."""
    found: list[str] = []
    for match in DEMO_PHONE_PATTERN.finditer(text):
        found.append(match.group(0))
    for match in INTL_PHONE_PATTERN.finditer(text):
        found.append(match.group(0))
    for match in LONG_PHONE_PATTERN.finditer(text):
        candidate = match.group(0).strip()
        # Ignore date-like patterns such as 2025-07-25 or 09-10-2026
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", candidate) or re.fullmatch(
            r"\d{2}-\d{2}-\d{4}", candidate
        ):
            continue
        digits = re.sub(r"\D", "", candidate)
        if len(digits) >= 7:
            found.append(candidate)
    for match in SHORT_PHONE_CUE_PATTERN.finditer(text):
        found.append(match.group(1))
    return found


def resolve_text_placeholders(
    text: str, placeholder_map: dict[str, str]
) -> tuple[str, list[str]]:
    """Replace valid placeholders in text and return resolved text plus unknown keys."""
    unknown: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in placeholder_map:
            return placeholder_map[key]
        unknown.append(key)
        return match.group(0)

    resolved = PLACEHOLDER_PATTERN.sub(_replace, text)
    return resolved, unknown


def resolve_sop_placeholders(
    sop: SOPDocument, config: CollegeConfig, registry: SourceRegistry
) -> SOPDocument:
    """Return a copy of SOPDocument with all valid phone placeholders filled in."""
    placeholder_map = build_placeholder_map(config, registry)
    resolved_chapters: list[Chapter] = []
    for chapter in sop.chapters:
        new_steps: list[Step] = []
        for step in chapter.steps:
            resolved_step_text, _ = resolve_text_placeholders(step.text, placeholder_map)
            new_steps.append(step.model_copy(update={"text": resolved_step_text}))
        new_warnings = [
            resolve_text_placeholders(w, placeholder_map)[0] for w in chapter.warnings
        ]
        resolved_chapters.append(
            chapter.model_copy(update={"steps": new_steps, "warnings": new_warnings})
        )
    return sop.model_copy(update={"chapters": resolved_chapters})


def _check_chapters_present(
    chapters: list[Chapter], issues: list[ProblemItem]
) -> None:
    """Check the exact 12-chapter sequence, titles, and required content."""
    expected_numbers = list(EXPECTED_CHAPTERS)
    expected_number_set = set(expected_numbers)
    chapter_numbers = [chapter.number for chapter in chapters]
    by_number: dict[int, Chapter] = {}
    seen_numbers: set[int] = set()

    for chapter in chapters:
        if chapter.number not in expected_number_set:
            issues.append(
                ProblemItem(
                    severity="critical",
                    chapter_number=chapter.number,
                    code="UNEXPECTED_CHAPTER",
                    message=f"Chapter number {chapter.number} is not in the required 1-12 sequence.",
                )
            )
            continue
        if chapter.number in seen_numbers:
            issues.append(
                ProblemItem(
                    severity="critical",
                    chapter_number=chapter.number,
                    code="DUPLICATE_CHAPTER",
                    message=f"Chapter {chapter.number} appears more than once.",
                )
            )
            continue
        seen_numbers.add(chapter.number)
        by_number[chapter.number] = chapter

    if (
        len(chapter_numbers) == len(expected_numbers)
        and set(chapter_numbers) == expected_number_set
        and chapter_numbers != expected_numbers
    ):
        issues.append(
            ProblemItem(
                severity="critical",
                code="CHAPTER_ORDER_MISMATCH",
                message="The SOP chapters must appear once each in the required 1-12 order.",
            )
        )

    for num, expected_title in EXPECTED_CHAPTERS.items():
        chapter = by_number.get(num)
        if chapter is None:
            issues.append(
                ProblemItem(
                    severity="critical",
                    chapter_number=num,
                    code="MISSING_CHAPTER",
                    message=f"Chapter {num} ({expected_title}) is missing.",
                )
            )
            continue
        if chapter.title.strip() != expected_title:
            issues.append(
                ProblemItem(
                    severity="critical",
                    chapter_number=num,
                    code="CHAPTER_TITLE_MISMATCH",
                    message=(
                        f'Chapter {num} must be titled "{expected_title}", '
                        f'not "{chapter.title.strip()}".'
                    ),
                )
            )
        if not chapter.title.strip() or not chapter.purpose.strip() or not chapter.steps:
            issues.append(
                ProblemItem(
                    severity="critical",
                    chapter_number=num,
                    code="EMPTY_CHAPTER",
                    message=f"Chapter {num} ({chapter.title or expected_title}) has empty purpose or steps.",
                )
            )


def _check_step_citations(
    chapter_num: int,
    step: Step,
    registry: SourceRegistry,
    issues: list[ProblemItem],
) -> None:
    """Validate source existence and prevent unverified sources establishing duties."""
    if not step.source_ids and not step.is_recommendation:
        issues.append(
            ProblemItem(
                severity="critical",
                chapter_number=chapter_num,
                step_id=step.id,
                code="MISSING_SOURCE_FOR_DUTY",
                message=(
                    f"Step {step.id} in chapter {chapter_num} states a duty without a source ID. "
                    "Add a valid source_id or mark is_recommendation: true."
                ),
            )
        )

    for source_id in step.source_ids:
        if not registry.has_source(source_id):
            issues.append(
                ProblemItem(
                    severity="critical",
                    chapter_number=chapter_num,
                    step_id=step.id,
                    code="UNKNOWN_SOURCE_ID",
                    message=f"Step {step.id} cites unknown source ID '{source_id}'.",
                )
            )
            continue
        if step.is_recommendation:
            continue
        if registry.is_draft(source_id):
            issues.append(
                ProblemItem(
                    severity="critical",
                    chapter_number=chapter_num,
                    step_id=step.id,
                    code="DRAFT_SOURCE_FOR_LEGAL_DUTY",
                    message=(
                        f"Step {step.id} uses draft source '{source_id}' for a legal or official duty. "
                        "Draft sources may only support recommendations."
                    ),
                )
            )
        elif not registry.get_source(source_id).verified_by_human:
            issues.append(
                ProblemItem(
                    severity="critical",
                    chapter_number=chapter_num,
                    step_id=step.id,
                    code="UNVERIFIED_SOURCE_FOR_LEGAL_DUTY",
                    message=(
                        f"Step {step.id} uses unverified source '{source_id}' for a legal or official duty. "
                        "A human must verify the source before it can establish a duty; mark the step "
                        "as a recommendation until then."
                    ),
                )
            )


def _check_text_safety_and_phones(
    chapter_num: int,
    step_id: str | None,
    raw_text: str,
    placeholder_map: dict[str, str],
    allowed_phones: set[str],
    issues: list[ProblemItem],
) -> None:
    """Check a text block for unknown placeholders, unauthorized phones, and banned text."""
    resolved_text, unknown_keys = resolve_text_placeholders(raw_text, placeholder_map)
    for key in unknown_keys:
        issues.append(
            ProblemItem(
                severity="critical",
                chapter_number=chapter_num,
                step_id=step_id,
                code="UNKNOWN_CONTACT_PLACEHOLDER",
                message=f"Unknown contact placeholder '{{{{{key}}}}}' found.",
            )
        )

    for candidate in extract_phone_candidates(resolved_text):
        normalized = _normalize_phone_candidate(candidate)
        if normalized not in allowed_phones:
            issues.append(
                ProblemItem(
                    severity="critical",
                    chapter_number=chapter_num,
                    step_id=step_id,
                    code="UNAUTHORIZED_PHONE_NUMBER",
                    message=f"Phone number '{candidate}' is not in college config or sources.yaml.",
                )
            )

    for code, pattern, desc in BANNED_PATTERNS:
        if _is_banned_match(code, pattern, resolved_text):
            issues.append(
                ProblemItem(
                    severity="critical",
                    chapter_number=chapter_num,
                    step_id=step_id,
                    code=code,
                    message=desc,
                )
            )


def collect_cited_source_ids(sop: SOPDocument) -> list[str]:
    """Return sorted unique source IDs cited across all SOP steps."""
    cited: set[str] = set()
    for chapter in sop.chapters:
        for step in chapter.steps:
            cited.update(step.source_ids)
    return sorted(cited)


def validate_sop(
    sop: SOPDocument,
    config: CollegeConfig,
    registry: SourceRegistry,
    extra_issues: list[ProblemItem] | None = None,
) -> ValidationReport:
    """Run all deterministic code checks and merge optional agent-found issues."""
    issues: list[ProblemItem] = list(extra_issues or [])
    placeholder_map = build_placeholder_map(config, registry)
    allowed_phones = get_allowed_phones(config, registry)

    _check_chapters_present(sop.chapters, issues)

    for chapter in sop.chapters:
        for warning in chapter.warnings:
            _check_text_safety_and_phones(
                chapter.number,
                None,
                warning,
                placeholder_map,
                allowed_phones,
                issues,
            )
        for step in chapter.steps:
            _check_step_citations(chapter.number, step, registry, issues)
            _check_text_safety_and_phones(
                chapter.number,
                step.id,
                step.text,
                placeholder_map,
                allowed_phones,
                issues,
            )

    critical_count = sum(1 for item in issues if item.severity == "critical")
    major_count = sum(1 for item in issues if item.severity == "major")
    minor_count = sum(1 for item in issues if item.severity == "minor")

    gate_failures = derive_gate_failures(issues)
    validation_blockers = derive_validation_blockers(issues)
    passed = (
        critical_count == 0
        and len(gate_failures) == 0
        and len(validation_blockers) == 0
    )

    return ValidationReport(
        passed=passed,
        critical_count=critical_count,
        major_count=major_count,
        minor_count=minor_count,
        issues=issues,
        gate_failures=gate_failures,
        validation_blockers=validation_blockers,
    )


LEGAL_DUTY_SOURCE_CODES = {
    "MISSING_SOURCE_FOR_DUTY",
    "DRAFT_SOURCE_FOR_LEGAL_DUTY",
    "UNVERIFIED_SOURCE_FOR_LEGAL_DUTY",
}
UNKNOWN_SOURCE_CODES = {"UNKNOWN_SOURCE_ID"}
PHONE_GATE_CODES = {
    "UNAUTHORIZED_PHONE_NUMBER",
    "UNKNOWN_CONTACT_PLACEHOLDER",
}
CHAPTER_GATE_CODES = {
    "MISSING_CHAPTER",
    "EMPTY_CHAPTER",
}
SAFETY_GATE_CODES = (
    LEGAL_DUTY_SOURCE_CODES
    | UNKNOWN_SOURCE_CODES
    | PHONE_GATE_CODES
    | CHAPTER_GATE_CODES
)


def _is_safety_critical(issue: ProblemItem) -> bool:
    """Return True if a critical issue represents a safety failure."""
    if issue.severity != "critical":
        return False
    if issue.code in SAFETY_GATE_CODES:
        return False
    return (
        issue.code.startswith("BANNED_")
        or issue.code.startswith("CRITICAL_SAFETY")
        or issue.code == "SAFETY_CRITICAL"
    )


def derive_gate_failures(issues: list[ProblemItem]) -> list[str]:
    """Return failures for the five blocking safety gates."""
    codes = {item.code for item in issues}
    failures: list[str] = []

    if any(_is_safety_critical(item) for item in issues):
        failures.append("Safety Gate 1: Critical safety failure.")
    if codes & LEGAL_DUTY_SOURCE_CODES:
        failures.append(
            "Safety Gate 2: Legal or official duty is missing a valid source."
        )
    if codes & UNKNOWN_SOURCE_CODES:
        failures.append("Safety Gate 3: Source ID is not in data/sources.yaml.")
    if codes & PHONE_GATE_CODES:
        failures.append(
            "Safety Gate 4: Phone number or contact is not in configuration or sources.yaml."
        )
    if codes & CHAPTER_GATE_CODES:
        failures.append("Safety Gate 5: One of the 12 chapters is missing or empty.")

    return failures


def derive_validation_blockers(issues: list[ProblemItem]) -> list[str]:
    """Return deterministic blockers for critical issues outside the five gates."""
    blockers: list[str] = []

    other_critical = [
        item
        for item in issues
        if item.severity == "critical"
        and not _is_safety_critical(item)
        and item.code not in SAFETY_GATE_CODES
    ]
    if other_critical:
        blockers.append(
            "Validation Blocker: Critical compliance or structural problem found."
        )

    return blockers
