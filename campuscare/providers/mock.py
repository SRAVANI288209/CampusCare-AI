"""Deterministic offline mock provider reading data/mock_sop.yaml."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from campuscare.errors import ProviderError
from campuscare.models import (
    Chapter,
    ChapterOutline,
    CollegeConfig,
    ComplianceOutput,
    EvaluatorOutput,
    PlanningOutput,
    ProblemItem,
    ResearchChapterSources,
    ResearchOutput,
    RevisionOutput,
    RubricLineScore,
    SafetyOutput,
    Step,
)
from campuscare.rubric import RUBRIC_SPEC

DEFAULT_MOCK_DATA_PATH = Path("data/mock_sop.yaml")


class MockProvider:
    """Deterministic offline provider with zero network calls and zero randomness."""

    name = "mock"

    def __init__(
        self,
        *,
        scenario: str = "needs_one_fix",
        mock_data_path: Path | str = DEFAULT_MOCK_DATA_PATH,
    ) -> None:
        """Initialize the deterministic mock provider for one of the 3 scenarios."""
        if scenario not in {"pass_first_time", "needs_one_fix", "never_safe"}:
            raise ProviderError(
                code="INVALID_MOCK_SCENARIO",
                message=f"Unknown mock scenario '{scenario}'.",
                fix="Use pass_first_time, needs_one_fix, or never_safe.",
            )
        self.scenario = scenario
        path = Path(mock_data_path)
        if not path.exists():
            raise ProviderError(
                code="MOCK_DATA_MISSING",
                message=f"Mock SOP data file not found: {path}.",
                fix="Ensure data/mock_sop.yaml exists in the workspace.",
            )
        self._data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))

    def generate(
        self,
        *,
        task: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        context: dict[str, Any],
    ) -> BaseModel:
        """Return deterministic structured data matching the requested task and schema."""
        del system, user
        handlers = {
            "research": self._handle_research,
            "planning": self._handle_planning,
            "writer": self._handle_writer,
            "safety": self._handle_safety,
            "compliance": self._handle_compliance,
            "evaluator": self._handle_evaluator,
            "revision": self._handle_revision,
        }
        handler = handlers.get(task)
        if handler is None:
            raise ProviderError(
                code="UNSUPPORTED_MOCK_TASK",
                message=f"MockProvider does not support task '{task}'.",
                fix="Use one of the 7 registered agent task names.",
            )
        result = handler(context)
        return schema.model_validate(result.model_dump())

    def _format_vars(self, config: CollegeConfig) -> dict[str, str]:
        """Build template variables from CollegeConfig without embedding phone digits."""
        return {
            "college_name": config.college.name,
            "city": config.college.city,
            "state": config.college.state,
            "student_count": str(config.college.student_count),
            "has_hostel_text": "Yes" if config.college.has_hostel else "No",
            "counsellor_role": config.contacts.counsellor.role,
            "counsellor_hours": config.contacts.counsellor.hours,
            "medical_officer_role": config.contacts.medical_officer.role,
            "medical_hours": config.contacts.medical_officer.hours,
            "hostel_warden_role": config.contacts.hostel_warden.role,
            "warden_hours": config.contacts.hostel_warden.hours,
            "security_role": config.contacts.security.role,
            "security_hours": config.contacts.security.hours,
            "dean_role": config.contacts.dean.role,
            "nearest_hospital_name": config.contacts.nearest_hospital.name,
        }

    @staticmethod
    def _apply_vars(text: str, fmt: dict[str, str]) -> str:
        """Substitute single-brace template vars while preserving {{...}} placeholders."""
        out = text
        for key, value in fmt.items():
            out = out.replace(f"{{{key}}}", value)
        return out

    def _build_chapter(
        self, raw_chapter: dict[str, Any], config: CollegeConfig
    ) -> Chapter:
        """Interpolate college variables into a raw YAML chapter dictionary."""
        fmt = self._format_vars(config)
        steps = [
            Step(
                id=str(raw_step["id"]),
                text=self._apply_vars(str(raw_step["text"]), fmt),
                owner_role=str(raw_step["owner_role"]),
                time_limit=str(raw_step["time_limit"]),
                source_ids=list(raw_step.get("source_ids", [])),
                is_recommendation=bool(raw_step.get("is_recommendation", False)),
            )
            for raw_step in raw_chapter["steps"]
        ]
        warnings = [
            self._apply_vars(str(w), fmt) for w in raw_chapter.get("warnings", [])
        ]
        return Chapter(
            number=int(raw_chapter["number"]),
            title=str(raw_chapter["title"]),
            purpose=self._apply_vars(str(raw_chapter["purpose"]), fmt),
            steps=steps,
            warnings=warnings,
        )

    def _get_clean_chapter_raw(self, chapter_number: int) -> dict[str, Any]:
        """Look up the clean baseline chapter definition by number."""
        for item in self._data["chapters"]:
            if int(item["number"]) == chapter_number:
                return item
        raise ProviderError(
            code="MOCK_CHAPTER_MISSING",
            message=f"Mock data missing chapter {chapter_number}.",
            fix="Check data/mock_sop.yaml for all 12 chapters.",
        )

    def _handle_research(self, context: dict[str, Any]) -> ResearchOutput:
        """Return deterministic source mappings for all 12 chapters."""
        del context
        mappings = [
            ResearchChapterSources.model_validate(item)
            for item in self._data["research_map"]
        ]
        return ResearchOutput(chapter_sources=mappings)

    def _handle_planning(self, context: dict[str, Any]) -> PlanningOutput:
        """Return deterministic outlines for all 12 chapters."""
        config: CollegeConfig = context["config"]
        fmt = self._format_vars(config)
        research_map = {
            item["chapter_number"]: list(item["source_ids"])
            for item in self._data["research_map"]
        }
        outlines: list[ChapterOutline] = []
        for raw_ch in self._data["chapters"]:
            num = int(raw_ch["number"])
            outlines.append(
                ChapterOutline(
                    number=num,
                    title=str(raw_ch["title"]),
                    purpose=self._apply_vars(str(raw_ch["purpose"]), fmt),
                    key_points=[str(s["id"]) for s in raw_ch["steps"]],
                    source_ids=research_map.get(num, []),
                )
            )
        return PlanningOutput(chapters=outlines)

    def _handle_writer(self, context: dict[str, Any]) -> Chapter:
        """Write one chapter at a time according to the selected mock scenario."""
        config: CollegeConfig = context["config"]
        chapter_number = int(context["chapter_number"])

        if self.scenario == "needs_one_fix" and chapter_number == 7:
            raw_ch = self._data["scenarios"]["needs_one_fix_weak_ch7"]
            return self._build_chapter(raw_ch, config)
        if self.scenario == "never_safe" and chapter_number == 5:
            raw_ch = self._data["scenarios"]["never_safe_bad_ch5"]
            return self._build_chapter(raw_ch, config)

        raw_ch = self._get_clean_chapter_raw(chapter_number)
        return self._build_chapter(raw_ch, config)

    def _handle_safety(self, context: dict[str, Any]) -> SafetyOutput:
        """Inspect the SOP for mock scenario weaknesses without modifying text."""
        sop_chapters: list[Chapter] = context["sop"].chapters
        problems: list[ProblemItem] = []
        for ch in sop_chapters:
            if ch.number == 7 and any(
                "wait until morning" in step.text.lower() for step in ch.steps
            ):
                problems.append(
                    ProblemItem(
                        severity="major",
                        chapter_number=7,
                        step_id="7.1",
                        code="DELAYED_NIGHT_RESPONSE",
                        message=(
                            "Chapter 7 allows waiting until morning during a night crisis "
                            "and lacks 24x7 medical cover and national emergency escalation."
                        ),
                    )
                )
        return SafetyOutput(problems=problems)

    def _handle_compliance(self, context: dict[str, Any]) -> ComplianceOutput:
        """Inspect the SOP for unknown or unverified sources used for duties."""
        sop_chapters: list[Chapter] = context["sop"].chapters
        allowed_ids = set(context["allowed_source_ids"])
        registry = context["registry"]
        problems: list[ProblemItem] = []
        for ch in sop_chapters:
            for step in ch.steps:
                for sid in step.source_ids:
                    if sid not in allowed_ids:
                        problems.append(
                            ProblemItem(
                                severity="critical",
                                chapter_number=ch.number,
                                step_id=step.id,
                                code="UNKNOWN_SOURCE_ID",
                                message=f"Compliance check found unknown source ID '{sid}'.",
                            )
                        )
                    elif not step.is_recommendation:
                        source = registry.get_source(sid)
                        if registry.is_draft(sid):
                            problems.append(
                                ProblemItem(
                                    severity="critical",
                                    chapter_number=ch.number,
                                    step_id=step.id,
                                    code="DRAFT_SOURCE_FOR_LEGAL_DUTY",
                                    message=f"Draft source '{sid}' cannot support a legal or official duty.",
                                )
                            )
                        elif not source.verified_by_human:
                            problems.append(
                                ProblemItem(
                                    severity="critical",
                                    chapter_number=ch.number,
                                    step_id=step.id,
                                    code="UNVERIFIED_SOURCE_FOR_LEGAL_DUTY",
                                    message=f"Unverified source '{sid}' cannot establish a legal or official duty.",
                                )
                            )
        return ComplianceOutput(problems=problems)

    def _handle_evaluator(self, context: dict[str, Any]) -> EvaluatorOutput:
        """Score the 7 rubric lines deterministically without computing total or pass/fail."""
        problems: list[ProblemItem] = context.get("problems", [])
        weak_chapters = sorted(
            {p.chapter_number for p in problems if p.chapter_number is not None}
        )

        if not problems:
            marks = {
                "safety_escalation": 23,
                "evidence_citations": 18,
                "legal_privacy": 14,
                "clear_steps": 14,
                "completeness": 9,
                "roles": 9,
                "readability": 5,
            }
            summary = "All 12 chapters satisfy safety, legal source, and clarity checks."
        elif 5 in weak_chapters:
            marks = {
                "safety_escalation": 16,
                "evidence_citations": 10,
                "legal_privacy": 11,
                "clear_steps": 12,
                "completeness": 9,
                "roles": 9,
                "readability": 5,
            }
            summary = "Chapter 5 contains an invalid citation that blocks approval."
        else:
            marks = {
                "safety_escalation": 17,
                "evidence_citations": 16,
                "legal_privacy": 13,
                "clear_steps": 11,
                "completeness": 8,
                "roles": 8,
                "readability": 5,
            }
            summary = "Chapter 7 night escalation needs revision before human review."

        reasons = {
            "safety_escalation": (
                "Assesses emergency-call priority, escalation order, and safety safeguards."
            ),
            "evidence_citations": (
                "Assesses citation coverage and traceability; citation presence alone "
                "does not establish human verification."
            ),
            "legal_privacy": (
                "Assesses coverage of confidentiality boundaries and applicable legal duties."
            ),
            "clear_steps": (
                "Assesses whether staff actions, sequence, and timing are explicit."
            ),
            "completeness": (
                "Assesses coverage of the required chapters and key response stages."
            ),
            "roles": (
                "Assesses whether response responsibilities have clear owner roles."
            ),
            "readability": (
                "Assesses concise, understandable wording and consistent step structure."
            ),
        }
        lines = [
            RubricLineScore(
                key=key,
                label=label,
                max_marks=max_marks,
                marks=marks[key],
                reason=reasons[key],
            )
            for key, label, max_marks in RUBRIC_SPEC
        ]
        return EvaluatorOutput(
            rubric_scores=lines,
            weak_chapters=weak_chapters,
            summary=summary,
        )

    def _handle_revision(self, context: dict[str, Any]) -> RevisionOutput:
        """Revise only the flagged chapters according to the active mock scenario."""
        config: CollegeConfig = context["config"]
        target_chapters: list[int] = [int(n) for n in context["target_chapters"]]
        revised: list[Chapter] = []
        for ch_num in target_chapters:
            if self.scenario == "never_safe" and ch_num == 5:
                raw_ch = self._data["scenarios"]["never_safe_bad_ch5"]
                revised.append(self._build_chapter(raw_ch, config))
            else:
                raw_ch = self._get_clean_chapter_raw(ch_num)
                revised.append(self._build_chapter(raw_ch, config))
        return RevisionOutput(chapters=revised)
