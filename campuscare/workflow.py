"""LangGraph orchestration workflow for CampusCare AI SOP generation."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, TypedDict

from langgraph.graph import END, StateGraph

from campuscare.agents.compliance import ComplianceAgent
from campuscare.agents.evaluator import EvaluatorAgent
from campuscare.agents.planning import PlanningAgent
from campuscare.agents.research import ResearchAgent
from campuscare.agents.revision import RevisionAgent
from campuscare.agents.safety import SafetyAgent
from campuscare.agents.writer import WriterAgent
from campuscare.audit import AuditLogger
from campuscare.evidence import SourceRegistry
from campuscare.exporter import export_run_outputs, sanitize_sop_for_export
from campuscare.models import (
    Chapter,
    CollegeConfig,
    EvaluationReport,
    FailureReport,
    PlanningOutput,
    ProblemItem,
    ResearchOutput,
    RunStatus,
    SOPDocument,
    ValidationReport,
)
from campuscare.providers.base import LLMProvider
from campuscare.rubric import evaluate_rubric
from campuscare.validators import (
    EXPECTED_CHAPTERS,
    collect_cited_source_ids,
    resolve_sop_placeholders,
    validate_sop,
)

AGENT_NAMES = [
    "research",
    "planning",
    "writer",
    "safety",
    "compliance",
    "evaluator",
    "revision",
]


class WorkflowState(TypedDict, total=False):
    """Mutable state carried across LangGraph workflow nodes."""

    run_id: str
    output_dir: Path
    config: CollegeConfig
    registry: SourceRegistry
    research: ResearchOutput
    planning: PlanningOutput
    sop: SOPDocument
    safety_problems: list[ProblemItem]
    compliance_problems: list[ProblemItem]
    validation: ValidationReport
    evaluation: EvaluationReport
    revision_count: int
    try_number: int
    finished_steps: list[str]
    agent_states: dict[str, str]
    status: RunStatus
    failure_report: FailureReport | None
    written_files: dict[str, Path]
    pdf_error: str | None


@dataclass
class WorkflowResult:
    """Structured result returned after the LangGraph workflow completes."""

    run_id: str
    output_dir: Path
    status: RunStatus
    sop: SOPDocument
    validation: ValidationReport
    evaluation: EvaluationReport
    written_files: dict[str, Path]
    pdf_error: str | None
    failure_report: FailureReport | None


def _build_initial_agent_states() -> dict[str, str]:
    """Initialize all seven agent statuses to waiting."""
    return {name: "waiting" for name in AGENT_NAMES}


def _dedupe_problems(items: list[ProblemItem]) -> list[ProblemItem]:
    """Remove duplicate problems while preserving order."""
    seen: set[tuple[str, int | None, str | None, str, str]] = set()
    unique: list[ProblemItem] = []
    for item in items:
        key = (
            item.severity,
            item.chapter_number,
            item.step_id,
            item.code,
            item.message,
        )
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _normalize_safety_problems(items: list[ProblemItem]) -> list[ProblemItem]:
    """Ensure critical SafetyAgent issues trigger Safety Gate 1."""
    normalized: list[ProblemItem] = []
    for item in items:
        if item.severity == "critical" and not (
            item.code.startswith("BANNED_")
            or item.code.startswith("CRITICAL_SAFETY")
            or item.code == "SAFETY_CRITICAL"
        ):
            normalized.append(
                item.model_copy(update={"code": f"CRITICAL_SAFETY_{item.code}"})
            )
        else:
            normalized.append(item)
    return normalized


def _select_chapters_to_revise(
    validation: ValidationReport, evaluation: EvaluationReport
) -> list[int]:
    """Identify weak or flagged chapter numbers that require revision."""
    required_numbers = set(EXPECTED_CHAPTERS)
    flagged = {
        issue.chapter_number
        for issue in validation.issues
        if issue.chapter_number in required_numbers
    }
    flagged.update(
        number
        for number in evaluation.weak_chapters
        if number in required_numbers
    )
    return sorted(flagged)


def run_sop_workflow(
    *,
    run_id: str,
    output_dir: Path,
    config: CollegeConfig,
    registry: SourceRegistry,
    provider: LLMProvider,
    on_progress: Callable[[RunStatus], None] | None = None,
) -> WorkflowResult:
    """Compile and execute the 7-agent LangGraph SOP workflow."""
    audit = AuditLogger()
    research_agent = ResearchAgent(provider)
    planning_agent = PlanningAgent(provider)
    writer_agent = WriterAgent(provider)
    safety_agent = SafetyAgent(provider)
    compliance_agent = ComplianceAgent(provider)
    evaluator_agent = EvaluatorAgent(provider)
    revision_agent = RevisionAgent(provider)

    def _emit(
        state: WorkflowState,
        current_step: str,
        status_value: str = "running",
    ) -> RunStatus:
        status_obj = RunStatus(
            run_id=run_id,
            status=status_value,  # type: ignore[arg-type]
            current_step=current_step,
            finished_steps=list(state.get("finished_steps", [])),
            try_number=state.get("try_number", 1),
            revision_count=state.get("revision_count", 0),
            max_tries=config.settings.max_revisions,
            agent_states=dict(state.get("agent_states", _build_initial_agent_states())),
        )
        if on_progress is not None:
            on_progress(status_obj)
        return status_obj

    def load_config_node(state: WorkflowState) -> WorkflowState:
        agent_states = _build_initial_agent_states()
        finished = list(state.get("finished_steps", []))
        audit.record(
            step="load_config",
            agent="system",
            provider=provider.name,
            try_number=1,
            result="ok",
            payload_text=config.model_dump_json(),
        )
        finished.append("load_config")
        next_state: WorkflowState = {
            **state,
            "revision_count": 0,
            "try_number": 1,
            "finished_steps": finished,
            "agent_states": agent_states,
        }
        next_state["status"] = _emit(next_state, "load_config")
        return next_state

    def research_node(state: WorkflowState) -> WorkflowState:
        agent_states = dict(state["agent_states"])
        agent_states["research"] = "working"
        _emit({**state, "agent_states": agent_states}, "research")

        research_out = research_agent.run(config, registry)
        agent_states["research"] = "done"
        finished = list(state["finished_steps"]) + ["research"]
        audit.record(
            step="research",
            agent="research",
            provider=provider.name,
            try_number=state["try_number"],
            result="ok",
            payload_text=research_out.model_dump_json(),
        )
        next_state: WorkflowState = {
            **state,
            "research": research_out,
            "agent_states": agent_states,
            "finished_steps": finished,
        }
        next_state["status"] = _emit(next_state, "research")
        return next_state

    def planning_node(state: WorkflowState) -> WorkflowState:
        agent_states = dict(state["agent_states"])
        agent_states["planning"] = "working"
        _emit({**state, "agent_states": agent_states}, "planning")

        planning_out = planning_agent.run(config, state["research"])
        agent_states["planning"] = "done"
        finished = list(state["finished_steps"]) + ["planning"]
        audit.record(
            step="planning",
            agent="planning",
            provider=provider.name,
            try_number=state["try_number"],
            result="ok",
            payload_text=planning_out.model_dump_json(),
        )
        next_state: WorkflowState = {
            **state,
            "planning": planning_out,
            "agent_states": agent_states,
            "finished_steps": finished,
        }
        next_state["status"] = _emit(next_state, "planning")
        return next_state

    def writer_node(state: WorkflowState) -> WorkflowState:
        agent_states = dict(state["agent_states"])
        agent_states["writer"] = "working"
        _emit({**state, "agent_states": agent_states}, "writer")

        chapters: list[Chapter] = []
        for outline in sorted(state["planning"].chapters, key=lambda c: c.number):
            chapter = writer_agent.run(
                outline=outline,
                config=config,
                registry=registry,
            )
            chapters.append(chapter)

        cited = sorted(
            {sid for ch in chapters for step in ch.steps for sid in step.source_ids}
        )
        known_cited = [sid for sid in cited if registry.has_source(sid)]
        unverified = (not registry.all_verified(known_cited)) if known_cited else True

        sop = SOPDocument(
            college_name=config.college.name,
            city=config.college.city,
            state=config.college.state,
            has_hostel=config.college.has_hostel,
            generated_with_mock=(provider.name == "mock"),
            unverified_sources=unverified,
            chapters=chapters,
        )
        agent_states["writer"] = "done"
        finished = list(state["finished_steps"]) + ["writer"]
        audit.record(
            step="writer",
            agent="writer",
            provider=provider.name,
            try_number=state["try_number"],
            result=f"{len(chapters)}_chapters",
            payload_text=sop.model_dump_json(),
        )
        next_state: WorkflowState = {
            **state,
            "sop": sop,
            "agent_states": agent_states,
            "finished_steps": finished,
        }
        next_state["status"] = _emit(next_state, "writer")
        return next_state

    def safety_node(state: WorkflowState) -> WorkflowState:
        agent_states = dict(state["agent_states"])
        agent_states["safety"] = "working"
        _emit({**state, "agent_states": agent_states}, "safety")

        safety_out = safety_agent.run(state["sop"])
        problems = _normalize_safety_problems(safety_out.problems)
        has_problem = any(p.severity in {"critical", "major"} for p in problems)
        agent_states["safety"] = "problem" if has_problem else "done"
        finished = list(state["finished_steps"]) + ["safety"]
        audit.record(
            step="safety",
            agent="safety",
            provider=provider.name,
            try_number=state["try_number"],
            result=f"{len(problems)}_problems",
            payload_text=safety_out.model_dump_json(),
        )
        next_state: WorkflowState = {
            **state,
            "safety_problems": problems,
            "agent_states": agent_states,
            "finished_steps": finished,
        }
        next_state["status"] = _emit(next_state, "safety")
        return next_state

    def compliance_node(state: WorkflowState) -> WorkflowState:
        agent_states = dict(state["agent_states"])
        agent_states["compliance"] = "working"
        _emit({**state, "agent_states": agent_states}, "compliance")

        compliance_out = compliance_agent.run(state["sop"], registry)
        has_problem = any(
            p.severity in {"critical", "major"} for p in compliance_out.problems
        )
        agent_states["compliance"] = "problem" if has_problem else "done"
        finished = list(state["finished_steps"]) + ["compliance"]
        audit.record(
            step="compliance",
            agent="compliance",
            provider=provider.name,
            try_number=state["try_number"],
            result=f"{len(compliance_out.problems)}_problems",
            payload_text=compliance_out.model_dump_json(),
        )
        next_state: WorkflowState = {
            **state,
            "compliance_problems": compliance_out.problems,
            "agent_states": agent_states,
            "finished_steps": finished,
        }
        next_state["status"] = _emit(next_state, "compliance")
        return next_state

    def code_checks_node(state: WorkflowState) -> WorkflowState:
        combined_agent_problems = _dedupe_problems(
            list(state.get("safety_problems", []))
            + list(state.get("compliance_problems", []))
        )
        validation = validate_sop(
            state["sop"],
            config,
            registry,
            extra_issues=combined_agent_problems,
        )
        # Ensure deduped issue list and consistent counts
        deduped_issues = _dedupe_problems(validation.issues)
        validation = validation.model_copy(
            update={
                "issues": deduped_issues,
                "critical_count": sum(1 for i in deduped_issues if i.severity == "critical"),
                "major_count": sum(1 for i in deduped_issues if i.severity == "major"),
                "minor_count": sum(1 for i in deduped_issues if i.severity == "minor"),
            }
        )
        finished = list(state["finished_steps"]) + ["code_checks"]
        audit.record(
            step="code_checks",
            agent="validators",
            provider="python",
            try_number=state["try_number"],
            result="pass" if validation.passed else "blocked",
            payload_text=validation.model_dump_json(),
        )
        next_state: WorkflowState = {
            **state,
            "validation": validation,
            "finished_steps": finished,
        }
        next_state["status"] = _emit(next_state, "code_checks")
        return next_state

    def evaluator_node(state: WorkflowState) -> WorkflowState:
        agent_states = dict(state["agent_states"])
        agent_states["evaluator"] = "working"
        _emit({**state, "agent_states": agent_states}, "evaluator")

        eval_out = evaluator_agent.run(state["sop"], state["validation"].issues)
        evaluation = evaluate_rubric(
            eval_out,
            state["validation"],
            state["sop"],
            registry,
            pass_mark=config.settings.pass_mark,
            is_mock=(provider.name == "mock"),
        )
        agent_states["evaluator"] = "done" if evaluation.passed else "problem"
        finished = list(state["finished_steps"]) + ["evaluator"]
        audit.record(
            step="evaluator",
            agent="evaluator",
            provider=provider.name,
            try_number=state["try_number"],
            result=f"{evaluation.total_marks}_marks_{'pass' if evaluation.passed else 'fail'}",
            payload_text=evaluation.model_dump_json(),
        )
        next_state: WorkflowState = {
            **state,
            "evaluation": evaluation,
            "agent_states": agent_states,
            "finished_steps": finished,
        }
        next_state["status"] = _emit(next_state, "evaluator")
        return next_state

    def revision_node(state: WorkflowState) -> WorkflowState:
        new_revision_count = state["revision_count"] + 1
        new_try_number = new_revision_count + 1
        agent_states = dict(state["agent_states"])
        agent_states["revision"] = "working"
        _emit(
            {
                **state,
                "revision_count": new_revision_count,
                "try_number": new_try_number,
                "agent_states": agent_states,
            },
            "revision",
        )

        targets = _select_chapters_to_revise(state["validation"], state["evaluation"])
        rev_out = revision_agent.run(
            sop=state["sop"],
            target_chapters=targets,
            problems=state["validation"].issues,
            config=config,
            registry=registry,
        )
        replaced_by_num = {ch.number: ch for ch in rev_out.chapters if ch.number in set(targets)}
        updated_chapters = [
            replaced_by_num.get(ch.number, ch) for ch in state["sop"].chapters
        ]
        cited = collect_cited_source_ids(
            state["sop"].model_copy(update={"chapters": updated_chapters})
        )
        known_cited = [sid for sid in cited if registry.has_source(sid)]
        unverified = (not registry.all_verified(known_cited)) if known_cited else True
        updated_sop = state["sop"].model_copy(
            update={"chapters": updated_chapters, "unverified_sources": unverified}
        )

        agent_states["revision"] = "done"
        finished = list(state["finished_steps"]) + ["revision"]
        audit.record(
            step="revision",
            agent="revision",
            provider=provider.name,
            try_number=new_try_number,
            result=f"revised_chapters_{targets}",
            payload_text=rev_out.model_dump_json(),
        )
        next_state: WorkflowState = {
            **state,
            "sop": updated_sop,
            "revision_count": new_revision_count,
            "try_number": new_try_number,
            "agent_states": agent_states,
            "finished_steps": finished,
        }
        next_state["status"] = _emit(next_state, "revision")
        return next_state

    def export_pass_node(state: WorkflowState) -> WorkflowState:
        finished = list(state["finished_steps"]) + ["export"]
        final_status = RunStatus(
            run_id=run_id,
            status="ready_for_review",
            current_step="export",
            finished_steps=finished,
            try_number=state["try_number"],
            revision_count=state["revision_count"],
            max_tries=config.settings.max_revisions,
            agent_states=dict(state["agent_states"]),
        )
        audit.record(
            step="export",
            agent="exporter",
            provider="python",
            try_number=state["try_number"],
            result="ready_for_review",
            payload_text=final_status.model_dump_json(),
        )
        written, pdf_error = export_run_outputs(
            output_dir=output_dir,
            sop=state["sop"],
            config=config,
            registry=registry,
            validation=state["validation"],
            evaluation=state["evaluation"],
            audit_entries=audit.entries,
            status=final_status,
        )
        if on_progress is not None:
            on_progress(final_status)
        resolved_sop = sanitize_sop_for_export(
            resolve_sop_placeholders(state["sop"], config, registry),
            config,
            registry,
        )
        return {
            **state,
            "sop": resolved_sop,
            "finished_steps": finished,
            "status": final_status,
            "written_files": written,
            "pdf_error": pdf_error,
            "failure_report": None,
        }

    def export_fail_node(state: WorkflowState) -> WorkflowState:
        finished = list(state["finished_steps"]) + ["export_failure"]
        failure = FailureReport(
            run_id=run_id,
            status="stopped_needs_person",
            reason=(
                f"SOP did not pass after {state['revision_count']} revision cycles "
                f"(score {state['evaluation'].total_marks}/100)."
            ),
            try_number=state["try_number"],
            revision_count=state["revision_count"],
            gate_failures=list(state["evaluation"].gate_failures),
            validation_blockers=list(state["evaluation"].validation_blockers),
            remaining_problems=list(state["validation"].issues),
        )
        final_status = RunStatus(
            run_id=run_id,
            status="stopped_needs_person",
            current_step="export_failure",
            finished_steps=finished,
            try_number=state["try_number"],
            revision_count=state["revision_count"],
            max_tries=config.settings.max_revisions,
            agent_states=dict(state["agent_states"]),
        )
        audit.record(
            step="export_failure",
            agent="exporter",
            provider="python",
            try_number=state["try_number"],
            result="stopped_needs_person",
            payload_text=failure.model_dump_json(),
        )
        written, pdf_error = export_run_outputs(
            output_dir=output_dir,
            sop=state["sop"],
            config=config,
            registry=registry,
            validation=state["validation"],
            evaluation=state["evaluation"],
            audit_entries=audit.entries,
            status=final_status,
            failure_report=failure,
        )
        if on_progress is not None:
            on_progress(final_status)
        resolved_sop = sanitize_sop_for_export(
            resolve_sop_placeholders(state["sop"], config, registry),
            config,
            registry,
        )
        return {
            **state,
            "sop": resolved_sop,
            "finished_steps": finished,
            "status": final_status,
            "written_files": written,
            "pdf_error": pdf_error,
            "failure_report": failure,
        }

    def route_after_evaluator(state: WorkflowState) -> str:
        if state["evaluation"].passed:
            return "pass"
        targets = _select_chapters_to_revise(
            state["validation"], state["evaluation"]
        )
        if targets and state["revision_count"] < config.settings.max_revisions:
            return "revise"
        return "fail"

    graph = StateGraph(WorkflowState)
    graph.add_node("load_config", load_config_node)
    graph.add_node("research", research_node)
    graph.add_node("planning", planning_node)
    graph.add_node("writer", writer_node)
    graph.add_node("safety", safety_node)
    graph.add_node("compliance", compliance_node)
    graph.add_node("code_checks", code_checks_node)
    graph.add_node("evaluator", evaluator_node)
    graph.add_node("revision", revision_node)
    graph.add_node("export_pass", export_pass_node)
    graph.add_node("export_fail", export_fail_node)

    graph.set_entry_point("load_config")
    graph.add_edge("load_config", "research")
    graph.add_edge("research", "planning")
    graph.add_edge("planning", "writer")
    graph.add_edge("writer", "safety")
    graph.add_edge("safety", "compliance")
    graph.add_edge("compliance", "code_checks")
    graph.add_edge("code_checks", "evaluator")
    graph.add_conditional_edges(
        "evaluator",
        route_after_evaluator,
        {
            "pass": "export_pass",
            "revise": "revision",
            "fail": "export_fail",
        },
    )
    graph.add_edge("revision", "safety")
    graph.add_edge("export_pass", END)
    graph.add_edge("export_fail", END)

    app = graph.compile()
    final_state: WorkflowState = app.invoke(
        {"run_id": run_id, "output_dir": output_dir},
        config={"recursion_limit": 50},
    )
    return WorkflowResult(
        run_id=run_id,
        output_dir=output_dir,
        status=final_state["status"],
        sop=final_state["sop"],
        validation=final_state["validation"],
        evaluation=final_state["evaluation"],
        written_files=final_state["written_files"],
        pdf_error=final_state.get("pdf_error"),
        failure_report=final_state.get("failure_report"),
    )
