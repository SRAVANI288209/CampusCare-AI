"""Deterministic 100-mark rubric scoring and safety gate evaluation."""

from campuscare.evidence import SourceRegistry
from campuscare.models import (
    EvaluationReport,
    EvaluatorOutput,
    RubricLineScore,
    SOPDocument,
    ValidationReport,
)
from campuscare.validators import collect_cited_source_ids

RUBRIC_SPEC: list[tuple[str, str, int]] = [
    ("safety_escalation", "Safety and escalation", 25),
    ("evidence_citations", "Evidence and citations", 20),
    ("legal_privacy", "Legal and privacy", 15),
    ("clear_steps", "Clear steps", 15),
    ("completeness", "Completeness", 10),
    ("roles", "Roles", 10),
    ("readability", "Readability", 5),
]

MAX_TOTAL_MARKS = sum(max_marks for _, _, max_marks in RUBRIC_SPEC)
UNVERIFIED_SOURCES_LABEL = "DRAFT: sources not yet checked by a person"
MOCK_DEMO_LABEL = "Demo score from mock mode"


def normalize_rubric_scores(raw_scores: list[RubricLineScore]) -> list[RubricLineScore]:
    """Validate and align rubric lines to the official 7-line 100-mark specification."""
    by_key = {item.key: item for item in raw_scores}
    normalized: list[RubricLineScore] = []
    for key, label, max_marks in RUBRIC_SPEC:
        item = by_key.get(key)
        if item is None:
            raise ValueError(f"Missing required rubric line: {key}")
        if item.marks < 0 or item.marks > max_marks:
            raise ValueError(
                f"Marks for '{key}' must be between 0 and {max_marks}, got {item.marks}."
            )
        normalized.append(
            RubricLineScore(
                key=key,
                label=label,
                max_marks=max_marks,
                marks=item.marks,
                reason=item.reason,
            )
        )
    return normalized


def determine_band(total_marks: int, pass_mark: int = 85) -> str:
    """Return the rubric band label for a total score."""
    if total_marks >= pass_mark:
        return "ready for human review"
    if total_marks >= 70:
        return "fix the weak chapters"
    return "big changes needed"


def evaluate_rubric(
    evaluator_output: EvaluatorOutput,
    validation_report: ValidationReport,
    sop: SOPDocument,
    registry: SourceRegistry,
    *,
    pass_mark: int = 85,
    is_mock: bool = False,
) -> EvaluationReport:
    """Calculate total marks in Python, apply safety gates, and build EvaluationReport."""
    normalized_scores = normalize_rubric_scores(evaluator_output.rubric_scores)
    total_marks = sum(line.marks for line in normalized_scores)

    gate_failures = list(validation_report.gate_failures)
    validation_blockers = list(validation_report.validation_blockers)
    passed = (
        total_marks >= pass_mark
        and len(gate_failures) == 0
        and len(validation_blockers) == 0
    )
    band = determine_band(total_marks, pass_mark=pass_mark)
    decision = "Ready for human review" if passed else "Stopped: a person must check"

    cited_ids = collect_cited_source_ids(sop)
    known_cited = [sid for sid in cited_ids if registry.has_source(sid)]
    has_unverified = (not registry.all_verified(known_cited)) if known_cited else True
    if has_unverified:
        normalized_scores = [
            line.model_copy(
                update={
                    "reason": (
                        f"{line.reason.rstrip()} Source verification remains outstanding; "
                        "a person must verify applicable citations before approval."
                    )
                }
            )
            if line.key == "evidence_citations"
            else line
            for line in normalized_scores
        ]

    return EvaluationReport(
        total_marks=total_marks,
        max_marks=MAX_TOTAL_MARKS,
        band=band,
        decision=decision,
        passed=passed,
        is_mock=is_mock,
        demo_label=MOCK_DEMO_LABEL if is_mock else None,
        unverified_sources_label=UNVERIFIED_SOURCES_LABEL if has_unverified else None,
        rubric_scores=normalized_scores,
        gate_failures=gate_failures,
        validation_blockers=validation_blockers,
        weak_chapters=list(evaluator_output.weak_chapters),
    )


def can_human_approve(
    sop: SOPDocument,
    evaluation: EvaluationReport,
    registry: SourceRegistry,
) -> tuple[bool, str | None]:
    """Return whether human approval is allowed and the blocking reason if not."""
    if evaluation.gate_failures:
        return False, evaluation.gate_failures[0]
    if evaluation.validation_blockers:
        return False, evaluation.validation_blockers[0]
    if not evaluation.passed:
        return (
            False,
            f"Score {evaluation.total_marks}/100 is below the required pass mark.",
        )

    cited_ids = collect_cited_source_ids(sop)
    unknown = [sid for sid in cited_ids if not registry.has_source(sid)]
    if unknown:
        return False, f"Unknown source IDs cited: {', '.join(unknown)}."

    unverified = [
        sid for sid in cited_ids if not registry.get_source(sid).verified_by_human
    ]
    if unverified:
        return (
            False,
            f"Sources not yet verified by a person: {', '.join(unverified)}.",
        )
    return True, None
