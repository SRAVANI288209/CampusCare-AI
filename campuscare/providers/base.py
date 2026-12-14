"""Common Protocol interface for mock and real LLM providers."""

from typing import Any, Protocol

from pydantic import BaseModel


class LLMProvider(Protocol):
    """Protocol that every CampusCare AI provider must implement."""

    name: str

    def generate(
        self,
        *,
        task: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        context: dict[str, Any],
    ) -> BaseModel:
        """Generate a validated Pydantic output for the given agent task."""
        ...
