"""OpenAI provider using structured Pydantic outputs and .env configuration."""

import os
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from openai import OpenAI
from pydantic import BaseModel

from campuscare.errors import ProviderError

DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
REQUEST_TIMEOUT_SECONDS = 60.0
MAX_PROVIDER_RETRIES = 2


def read_env_setting(key: str, env_path: Path = Path(".env")) -> str | None:
    """Read a setting from .env or process environment without mutating globals."""
    if env_path.exists():
        values = dotenv_values(env_path)
        raw = values.get(key)
        if raw and raw.strip():
            return raw.strip()
    env_val = os.environ.get(key)
    if env_val and env_val.strip():
        return env_val.strip()
    return None


class OpenAIProvider:
    """Real AI provider backed by the OpenAI API with structured outputs."""

    name = "openai"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        env_path: Path = Path(".env"),
    ) -> None:
        """Load API key and model name from .env, failing clearly if key is missing."""
        resolved_key = (api_key or read_env_setting("OPENAI_API_KEY", env_path) or "").strip()
        if not resolved_key:
            raise ProviderError(
                code="MISSING_OPENAI_KEY",
                message="No OpenAI key found. Add it to .env, or use mock mode.",
                fix="Set OPENAI_API_KEY in .env or switch the provider to mock.",
            )
        self.model = (
            model or read_env_setting("OPENAI_MODEL", env_path) or DEFAULT_OPENAI_MODEL
        )
        self._client = OpenAI(
            api_key=resolved_key,
            timeout=REQUEST_TIMEOUT_SECONDS,
            max_retries=0,
        )

    def generate(
        self,
        *,
        task: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        context: dict[str, Any],
    ) -> BaseModel:
        """Call OpenAI structured output with timeout, low temperature, and 2 retries."""
        del task, context
        last_error: Exception | None = None
        for _ in range(MAX_PROVIDER_RETRIES + 1):
            try:
                kwargs: dict[str, Any] = {
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "response_format": schema,
                    "timeout": REQUEST_TIMEOUT_SECONDS,
                }
                if not self.model.startswith(("o1", "o3", "gpt-5")):
                    kwargs["temperature"] = 0.1
                completion = self._client.beta.chat.completions.parse(**kwargs)
                parsed = completion.choices[0].message.parsed
                if parsed is None:
                    raise ValueError("Model returned an empty structured payload.")
                return schema.model_validate(parsed.model_dump())
            except Exception as exc:  # noqa: BLE001
                last_error = exc

        raise ProviderError(
            code="OPENAI_REQUEST_FAILED",
            message=f"OpenAI failed after {MAX_PROVIDER_RETRIES + 1} attempts: {last_error}",
            fix="Check your OpenAI API key, network access, and model name, or use mock mode.",
        )
