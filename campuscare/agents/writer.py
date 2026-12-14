"""Writer agent: drafts one structured SOP chapter at a time."""

import json

from campuscare.agents import invoke_with_retries, load_prompt
from campuscare.evidence import SourceRegistry
from campuscare.models import Chapter, ChapterOutline, CollegeConfig
from campuscare.providers.base import LLMProvider


class WriterAgent:
    """Writes one finished Chapter per call using placeholders and cited sources."""

    def __init__(self, provider: LLMProvider) -> None:
        """Store the injected LLMProvider."""
        self.provider = provider
        self.system_prompt = load_prompt("writer")

    def run(
        self,
        *,
        outline: ChapterOutline,
        config: CollegeConfig,
        registry: SourceRegistry,
    ) -> Chapter:
        """Write a single Chapter from its outline and allowed source records."""
        allowed_sources = [
            registry.get_source(sid).model_dump()
            for sid in outline.source_ids
            if registry.has_source(sid)
        ]
        user_prompt = json.dumps(
            {
                "college": config.college.model_dump(),
                "contact_roles": {
                    "counsellor": config.contacts.counsellor.role,
                    "medical_officer": config.contacts.medical_officer.role,
                    "hostel_warden": config.contacts.hostel_warden.role,
                    "security": config.contacts.security.role,
                    "dean": config.contacts.dean.role,
                    "nearest_hospital": config.contacts.nearest_hospital.name,
                },
                "outline": outline.model_dump(),
                "allowed_sources": allowed_sources,
            },
            indent=2,
        )
        return invoke_with_retries(
            self.provider,
            task="writer",
            system=self.system_prompt,
            user=user_prompt,
            schema=Chapter,
            context={
                "config": config,
                "outline": outline,
                "chapter_number": outline.number,
                "registry": registry,
            },
        )
