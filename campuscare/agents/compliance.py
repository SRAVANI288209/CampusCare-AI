"""Compliance agent: checks source and legal compliance without editing text."""

import json

from campuscare.agents import invoke_with_retries, load_prompt
from campuscare.evidence import SourceRegistry
from campuscare.models import ComplianceOutput, SOPDocument
from campuscare.providers.base import LLMProvider


class ComplianceAgent:
    """Reviews citations, draft sources, and legal duties against sources.yaml."""

    def __init__(self, provider: LLMProvider) -> None:
        """Store the injected LLMProvider."""
        self.provider = provider
        self.system_prompt = load_prompt("compliance")

    def run(
        self, sop: SOPDocument, registry: SourceRegistry
    ) -> ComplianceOutput:
        """Return source and legal problems without altering the SOP."""
        allowed_ids = [entry.id for entry in registry.entries]
        user_prompt = json.dumps(
            {
                "sop": sop.model_dump(),
                "sources": [entry.model_dump() for entry in registry.entries],
            },
            indent=2,
        )
        return invoke_with_retries(
            self.provider,
            task="compliance",
            system=self.system_prompt,
            user=user_prompt,
            schema=ComplianceOutput,
            context={
                "sop": sop,
                "registry": registry,
                "allowed_source_ids": allowed_ids,
            },
        )
