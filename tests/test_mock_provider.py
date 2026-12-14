"""Tests for MockProvider, OpenAIProvider key checks, and agent retry behavior."""

import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from campuscare.agents import invoke_with_retries
from campuscare.config import load_college_config
from campuscare.evidence import load_sources
from campuscare.errors import PipelineError, ProviderError
from campuscare.models import (
    Chapter,
    ComplianceOutput,
    SOPDocument,
    Step,
    SafetyOutput,
)
from campuscare.providers.factory import create_provider
from campuscare.providers.mock import MockProvider
from campuscare.providers.openai_provider import OpenAIProvider


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block all outbound socket connections during tests."""

    def _deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", _deny_network)


def test_missing_openai_key_gives_clear_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test #10: missing OpenAI key raises a clear ProviderError, not a crash."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    empty_env = tmp_path / ".env"
    empty_env.write_text("OPENAI_API_KEY=\n", encoding="utf-8")

    with pytest.raises(ProviderError) as exc_info:
        OpenAIProvider(env_path=empty_env)

    assert "No OpenAI key found. Add it to .env, or use mock mode." in exc_info.value.message


def test_openai_provider_uses_structured_output_and_scoped_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify SDK options and that provider context is not sent to OpenAI."""
    constructor_args: dict[str, Any] = {}
    requests: list[dict[str, Any]] = []
    env_path = tmp_path / ".env"
    env_path.write_text(
        "OPENAI_API_KEY=synthetic-test-key\nOPENAI_MODEL=gpt-4o-mini\n",
        encoding="utf-8",
    )

    class FakeOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            constructor_args.update(kwargs)
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(parse=self.parse)
                )
            )

        def parse(self, **kwargs: Any) -> Any:
            requests.append(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(parsed=SafetyOutput(problems=[]))
                    )
                ]
            )

    monkeypatch.setattr("campuscare.providers.openai_provider.OpenAI", FakeOpenAI)
    provider = OpenAIProvider(env_path=env_path)

    result = provider.generate(
        task="safety",
        system="Synthetic system prompt",
        user="Synthetic college details only",
        schema=SafetyOutput,
        context={"synthetic_student_context": "must not be sent"},
    )

    assert isinstance(result, SafetyOutput)
    assert constructor_args["api_key"] == "synthetic-test-key"
    assert constructor_args["timeout"] == 60.0
    assert constructor_args["max_retries"] == 0
    assert provider.model == "gpt-4o-mini"
    assert requests[0]["response_format"] is SafetyOutput
    assert requests[0]["timeout"] == 60.0
    assert requests[0]["temperature"] == 0.1
    assert "must not be sent" not in repr(requests[0])

    reasoning_provider = OpenAIProvider(
        api_key="synthetic-test-key", model="o3-mini"
    )
    reasoning_provider.generate(
        task="safety",
        system="Synthetic system prompt",
        user="Synthetic college details",
        schema=SafetyOutput,
        context={},
    )
    assert requests[1]["model"] == "o3-mini"
    assert "temperature" not in requests[1]


def test_openai_provider_retries_failures_three_total_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify two retries after the initial failed structured-output request."""
    attempts = 0

    class FakeOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(parse=self.parse)
                )
            )

        def parse(self, **kwargs: Any) -> Any:
            nonlocal attempts
            del kwargs
            attempts += 1
            raise RuntimeError("synthetic provider failure")

    monkeypatch.setattr("campuscare.providers.openai_provider.OpenAI", FakeOpenAI)
    provider = OpenAIProvider(api_key="synthetic-test-key", model="gpt-4o-mini")

    with pytest.raises(ProviderError) as exc_info:
        provider.generate(
            task="safety",
            system="Synthetic system prompt",
            user="Synthetic college details",
            schema=SafetyOutput,
            context={},
        )

    assert attempts == 3
    assert exc_info.value.code == "OPENAI_REQUEST_FAILED"
    assert "after 3 attempts" in exc_info.value.message
    assert "use mock mode" in exc_info.value.fix


def test_factory_selects_mock_or_rejects_unknown() -> None:
    """Verify provider factory creates MockProvider and rejects unknown names."""
    provider = create_provider("mock", scenario="pass_first_time")
    assert provider.name == "mock"

    with pytest.raises(ProviderError) as exc_info:
        create_provider("unsupported")
    assert exc_info.value.code == "UNKNOWN_PROVIDER"


def test_mock_provider_deterministic_chapters() -> None:
    """Verify MockProvider produces identical chapter outputs across repeated calls."""
    config = load_college_config(Path("configs/college.yaml"))
    p1 = MockProvider(scenario="pass_first_time")
    p2 = MockProvider(scenario="pass_first_time")

    ch1 = p1.generate(
        task="writer",
        system="",
        user="",
        schema=type(
            p1.generate(
                task="writer",
                system="",
                user="",
                schema=__import__("campuscare.models", fromlist=["Chapter"]).Chapter,
                context={"config": config, "chapter_number": 1},
            )
        ),
        context={"config": config, "chapter_number": 1},
    )
    ch2 = p2.generate(
        task="writer",
        system="",
        user="",
        schema=type(ch1),
        context={"config": config, "chapter_number": 1},
    )
    assert ch1.model_dump() == ch2.model_dump()


def test_chapter_3_2_uses_compassionate_non_diagnostic_wording() -> None:
    """Verify generated Chapter 3.2 uses the approved compassionate wording."""
    config = load_college_config(Path("configs/college.yaml"))
    provider = MockProvider(scenario="pass_first_time")

    chapter = provider.generate(
        task="writer",
        system="",
        user="",
        schema=Chapter,
        context={"config": config, "chapter_number": 3},
    )
    step_3_2 = next(step for step in chapter.steps if step.id == "3.2")

    assert step_3_2.text == (
        "Respond calmly and compassionately to any expression of hopelessness or distress "
        "following an attempt. Do not blame, judge, or treat the person as a disciplinary "
        "issue. Arrange prompt support from qualified professionals."
    )


def test_chapter_9_2_uses_neutral_verified_reporting_procedure() -> None:
    """Verify Chapter 9.2 avoids an unverified universal reporting obligation."""
    config = load_college_config(Path("configs/college.yaml"))
    provider = MockProvider(scenario="pass_first_time")

    chapter = provider.generate(
        task="writer",
        system="",
        user="",
        schema=Chapter,
        context={"config": config, "chapter_number": 9},
    )
    step_9_2 = next(step for step in chapter.steps if step.id == "9.2")

    assert step_9_2.text == (
        "Follow applicable law and the institution's reporting procedures as confirmed "
        "by an authorized person. Do not assume this SOP establishes a universal "
        "police-reporting or annual-reporting obligation, recipient, or deadline; verify "
        "those details through the institution's authorized channel."
    )
    assert step_9_2.time_limit == "As specified by verified procedures"
    assert step_9_2.source_ids == ["SRC-002"]


def test_mock_compliance_flags_unverified_sources_on_duties() -> None:
    """Mock compliance must not treat an active but unverified source as authority."""
    registry = load_sources(Path("data/sources.yaml"))
    sop = SOPDocument(
        college_name="Synthetic College",
        city="Hyderabad",
        state="Telangana",
        has_hostel=True,
        chapters=[
            Chapter(
                number=1,
                title="Introduction",
                purpose="Synthetic test chapter.",
                steps=[
                    Step(
                        id="1.1",
                        text="Synthetic official duty.",
                        owner_role="Counsellor",
                        time_limit="Immediate",
                        source_ids=["SRC-001"],
                        is_recommendation=False,
                    )
                ],
            )
        ],
    )
    provider = MockProvider(scenario="pass_first_time")

    result = provider.generate(
        task="compliance",
        system="",
        user="",
        schema=ComplianceOutput,
        context={
            "sop": sop,
            "registry": registry,
            "allowed_source_ids": [entry.id for entry in registry.entries],
        },
    )

    assert isinstance(result, ComplianceOutput)
    assert any(
        problem.code == "UNVERIFIED_SOURCE_FOR_LEGAL_DUTY"
        for problem in result.problems
    )


def test_agent_retries_twice_on_invalid_output_shape() -> None:
    """Verify agents retry up to 2 times (3 total attempts) before raising PipelineError."""

    class _BadProvider:
        name = "bad_mock"

        def __init__(self, succeed_on_try: int | None) -> None:
            self.calls = 0
            self.succeed_on_try = succeed_on_try

        def generate(
            self,
            *,
            task: str,
            system: str,
            user: str,
            schema: type[BaseModel],
            context: dict[str, Any],
        ) -> BaseModel:
            del task, system, user, schema, context
            self.calls += 1
            if self.succeed_on_try is not None and self.calls >= self.succeed_on_try:
                return SafetyOutput(problems=[])
            raise ValueError("Simulated malformed JSON shape")

    flaky = _BadProvider(succeed_on_try=3)
    out = invoke_with_retries(
        flaky,
        task="safety",
        system="sys",
        user="usr",
        schema=SafetyOutput,
        context={},
    )
    assert out.problems == []
    assert flaky.calls == 3

    always_bad = _BadProvider(succeed_on_try=None)
    with pytest.raises(PipelineError) as exc_info:
        invoke_with_retries(
            always_bad,
            task="safety",
            system="sys",
            user="usr",
            schema=SafetyOutput,
            context={},
        )
    assert always_bad.calls == 3
    assert exc_info.value.code == "AGENT_INVALID_OUTPUT"
