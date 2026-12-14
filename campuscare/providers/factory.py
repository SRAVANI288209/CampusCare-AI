"""Factory to instantiate mock or OpenAI LLM providers."""

from pathlib import Path

from campuscare.errors import ProviderError
from campuscare.providers.base import LLMProvider
from campuscare.providers.mock import MockProvider
from campuscare.providers.openai_provider import OpenAIProvider, read_env_setting


def has_openai_key(env_path: Path = Path(".env")) -> bool:
    """Return True if an OpenAI API key is configured in .env or environment."""
    return bool(read_env_setting("OPENAI_API_KEY", env_path))


def create_provider(
    provider_name: str,
    *,
    scenario: str = "needs_one_fix",
    env_path: Path = Path(".env"),
) -> LLMProvider:
    """Create the requested provider ('mock' or 'openai')."""
    normalized = provider_name.strip().lower()
    if normalized == "mock":
        return MockProvider(scenario=scenario)
    if normalized == "openai":
        return OpenAIProvider(env_path=env_path)
    raise ProviderError(
        code="UNKNOWN_PROVIDER",
        message=f"Unsupported provider '{provider_name}'.",
        fix="Choose 'mock' or 'openai'.",
    )
