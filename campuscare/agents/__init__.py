"""Agent helpers and all seven CampusCare AI agents."""

from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError as PydanticValidationError

from campuscare.errors import PipelineError
from campuscare.providers.base import LLMProvider

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
MAX_SCHEMA_RETRIES = 2

TModel = TypeVar("TModel", bound=BaseModel)


def load_prompt(agent_name: str) -> str:
    """Load the markdown instruction prompt for an agent."""
    prompt_path = PROMPTS_DIR / f"{agent_name}.md"
    if not prompt_path.exists():
        raise PipelineError(
            code="PROMPT_NOT_FOUND",
            message=f"Prompt file missing for agent '{agent_name}': {prompt_path}.",
            fix="Restore the missing prompt markdown file in campuscare/prompts/.",
        )
    return prompt_path.read_text(encoding="utf-8")


def invoke_with_retries(
    provider: LLMProvider,
    *,
    task: str,
    system: str,
    user: str,
    schema: type[TModel],
    context: dict[str, Any],
    max_retries: int = MAX_SCHEMA_RETRIES,
) -> TModel:
    """Call provider.generate and validate Pydantic shape, retrying up to 2 times."""
    last_error: Exception | None = None
    for _ in range(max_retries + 1):
        try:
            raw = provider.generate(
                task=task,
                system=system,
                user=user,
                schema=schema,
                context=context,
            )
            return schema.model_validate(raw.model_dump())
        except (PydanticValidationError, ValueError, TypeError) as exc:
            last_error = exc

    raise PipelineError(
        code="AGENT_INVALID_OUTPUT",
        message=(
            f"Agent '{task}' returned an invalid output shape after "
            f"{max_retries + 1} attempts: {last_error}"
        ),
        fix="Check the agent prompt or try running in mock mode.",
    )
