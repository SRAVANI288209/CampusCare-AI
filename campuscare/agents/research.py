"""Research agent: maps official sources to the 12 SOP chapters."""

import json

from campuscare.agents import invoke_with_retries, load_prompt
from campuscare.evidence import SourceRegistry
from campuscare.models import CollegeConfig, ResearchOutput
from campuscare.providers.base import LLMProvider


class ResearchAgent:
    """Selects relevant sources from data/sources.yaml for each chapter."""

    def __init__(self, provider: LLMProvider) -> None:
        """Store the injected LLMProvider."""
        self.provider = provider
        self.system_prompt = load_prompt("research")

    def run(
        self, config: CollegeConfig, registry: SourceRegistry
    ) -> ResearchOutput:
        """Produce chapter-to-source mappings without inventing source IDs."""
        sources_payload = [entry.model_dump() for entry in registry.entries]
        user_prompt = json.dumps(
            {
                "college": config.college.model_dump(),
                "sources": sources_payload,
            },
            indent=2,
        )
        result = invoke_with_retries(
            self.provider,
            task="research",
            system=self.system_prompt,
            user=user_prompt,
            schema=ResearchOutput,
            context={"config": config, "registry": registry},
        )
        # Filter to known sources so Research never passes along an invented ID.
        cleaned = []
        for item in result.chapter_sources:
            valid_ids = [sid for sid in item.source_ids if registry.has_source(sid)]
            cleaned.append(item.model_copy(update={"source_ids": valid_ids}))
        return ResearchOutput(chapter_sources=cleaned)
