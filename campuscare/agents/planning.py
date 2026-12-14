"""Planning agent: creates outlines for all 12 SOP chapters."""

import json

from campuscare.agents import invoke_with_retries, load_prompt
from campuscare.models import CollegeConfig, PlanningOutput, ResearchOutput
from campuscare.providers.base import LLMProvider


class PlanningAgent:
    """Builds the 12-chapter outline without writing full SOP step text."""

    def __init__(self, provider: LLMProvider) -> None:
        """Store the injected LLMProvider."""
        self.provider = provider
        self.system_prompt = load_prompt("planning")

    def run(
        self, config: CollegeConfig, research: ResearchOutput
    ) -> PlanningOutput:
        """Generate structured outlines for chapters 1 through 12."""
        user_prompt = json.dumps(
            {
                "college": config.college.model_dump(),
                "research": research.model_dump(),
            },
            indent=2,
        )
        return invoke_with_retries(
            self.provider,
            task="planning",
            system=self.system_prompt,
            user=user_prompt,
            schema=PlanningOutput,
            context={"config": config, "research": research},
        )
