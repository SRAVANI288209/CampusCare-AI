"""Revision agent: rewrites only weak or flagged SOP chapters."""

import json

from campuscare.agents import invoke_with_retries, load_prompt
from campuscare.evidence import SourceRegistry
from campuscare.models import (
    Chapter,
    CollegeConfig,
    ProblemItem,
    RevisionOutput,
    SOPDocument,
)
from campuscare.providers.base import LLMProvider


class RevisionAgent:
    """Produces revised versions of weak chapters without altering clean chapters."""

    def __init__(self, provider: LLMProvider) -> None:
        """Store the injected LLMProvider."""
        self.provider = provider
        self.system_prompt = load_prompt("revision")

    def run(
        self,
        *,
        sop: SOPDocument,
        target_chapters: list[int],
        problems: list[ProblemItem],
        config: CollegeConfig,
        registry: SourceRegistry,
    ) -> RevisionOutput:
        """Revise only the specified chapter numbers and filter out any others."""
        target_set = set(target_chapters)
        selected_chapters: list[Chapter] = [
            ch for ch in sop.chapters if ch.number in target_set
        ]
        user_prompt = json.dumps(
            {
                "college": config.college.model_dump(),
                "target_chapters": sorted(target_set),
                "chapters_to_fix": [ch.model_dump() for ch in selected_chapters],
                "problems": [p.model_dump() for p in problems],
                "sources": [entry.model_dump() for entry in registry.entries],
            },
            indent=2,
        )
        result = invoke_with_retries(
            self.provider,
            task="revision",
            system=self.system_prompt,
            user=user_prompt,
            schema=RevisionOutput,
            context={
                "sop": sop,
                "target_chapters": sorted(target_set),
                "problems": problems,
                "config": config,
                "registry": registry,
            },
        )
        # Keep only requested target chapters so clean chapters cannot be modified.
        filtered = [ch for ch in result.chapters if ch.number in target_set]
        return RevisionOutput(chapters=filtered)
