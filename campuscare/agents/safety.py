"""Safety agent: checks the SOP for safety issues without modifying text."""

import json

from campuscare.agents import invoke_with_retries, load_prompt
from campuscare.models import SOPDocument, SafetyOutput
from campuscare.providers.base import LLMProvider


class SafetyAgent:
    """Reviews the 12-chapter SOP for critical, major, or minor safety issues."""

    def __init__(self, provider: LLMProvider) -> None:
        """Store the injected LLMProvider."""
        self.provider = provider
        self.system_prompt = load_prompt("safety")

    def run(self, sop: SOPDocument) -> SafetyOutput:
        """Return safety problems found in the SOP without altering any chapter."""
        user_prompt = json.dumps(sop.model_dump(), indent=2)
        return invoke_with_retries(
            self.provider,
            task="safety",
            system=self.system_prompt,
            user=user_prompt,
            schema=SafetyOutput,
            context={"sop": sop},
        )
