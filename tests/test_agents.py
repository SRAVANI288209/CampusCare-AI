"""Direct unit tests for each of the seven SOP agents."""

import socket

import pytest

from campuscare.agents.compliance import ComplianceAgent
from campuscare.agents.evaluator import EvaluatorAgent
from campuscare.agents.planning import PlanningAgent
from campuscare.agents.research import ResearchAgent
from campuscare.agents.revision import RevisionAgent
from campuscare.agents.safety import SafetyAgent
from campuscare.agents.writer import WriterAgent
from campuscare.config import load_college_config
from campuscare.evidence import load_sources
from campuscare.models import (
    PlanningOutput,
    RevisionOutput,
    ResearchOutput,
    SafetyOutput,
    ComplianceOutput,
    EvaluatorOutput,
    SOPDocument,
)
from campuscare.providers.mock import MockProvider


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep direct agent tests offline."""

    def deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", deny_network)


@pytest.fixture
def agent_context():
    config = load_college_config("configs/college.yaml")
    registry = load_sources("data/sources.yaml")
    provider = MockProvider(scenario="pass_first_time")
    return config, registry, provider


def _complete_sop(config, registry, provider) -> SOPDocument:
    research = ResearchAgent(provider).run(config, registry)
    planning = PlanningAgent(provider).run(config, research)
    chapters = [
        WriterAgent(provider).run(
            outline=outline,
            config=config,
            registry=registry,
        )
        for outline in sorted(planning.chapters, key=lambda item: item.number)
    ]
    return SOPDocument(
        college_name=config.college.name,
        city=config.college.city,
        state=config.college.state,
        has_hostel=config.college.has_hostel,
        generated_with_mock=True,
        unverified_sources=True,
        chapters=chapters,
    )


def test_research_agent_returns_pydantic_source_mapping(agent_context) -> None:
    config, registry, provider = agent_context
    output = ResearchAgent(provider).run(config, registry)

    assert isinstance(output, ResearchOutput)
    assert len(output.chapter_sources) == 12
    assert all(
        set(item.source_ids).issubset({source.id for source in registry.entries})
        for item in output.chapter_sources
    )


def test_planning_agent_returns_all_chapter_outlines(agent_context) -> None:
    config, registry, provider = agent_context
    research = ResearchAgent(provider).run(config, registry)
    output = PlanningAgent(provider).run(config, research)

    assert isinstance(output, PlanningOutput)
    assert [chapter.number for chapter in output.chapters] == list(range(1, 13))


def test_writer_agent_returns_one_pydantic_chapter(agent_context) -> None:
    config, registry, provider = agent_context
    research = ResearchAgent(provider).run(config, registry)
    planning = PlanningAgent(provider).run(config, research)
    output = WriterAgent(provider).run(
        outline=planning.chapters[0],
        config=config,
        registry=registry,
    )

    assert output.number == 1
    assert output.title
    assert output.steps


def test_safety_agent_returns_pydantic_problem_list(agent_context) -> None:
    config, registry, provider = agent_context
    sop = _complete_sop(config, registry, provider)
    output = SafetyAgent(provider).run(sop)

    assert isinstance(output, SafetyOutput)
    assert isinstance(output.problems, list)


def test_compliance_agent_returns_pydantic_problem_list(agent_context) -> None:
    config, registry, provider = agent_context
    sop = _complete_sop(config, registry, provider)
    output = ComplianceAgent(provider).run(sop, registry)

    assert isinstance(output, ComplianceOutput)
    assert isinstance(output.problems, list)


def test_evaluator_agent_returns_pydantic_rubric_output(agent_context) -> None:
    config, registry, provider = agent_context
    sop = _complete_sop(config, registry, provider)
    output = EvaluatorAgent(provider).run(sop, [])

    assert isinstance(output, EvaluatorOutput)
    assert len(output.rubric_scores) == 7
    assert sum(line.max_marks for line in output.rubric_scores) == 100


def test_revision_agent_rewrites_only_selected_chapters(agent_context) -> None:
    config, registry, provider = agent_context
    sop = _complete_sop(config, registry, provider)
    output = RevisionAgent(provider).run(
        sop=sop,
        target_chapters=[7],
        problems=[],
        config=config,
        registry=registry,
    )

    assert isinstance(output, RevisionOutput)
    assert [chapter.number for chapter in output.chapters] == [7]
