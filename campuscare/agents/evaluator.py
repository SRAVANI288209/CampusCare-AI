"""Evaluator agent: assigns rubric line marks and identifies weak chapters."""

import json

from campuscare.agents import invoke_with_retries, load_prompt
from campuscare.models import EvaluatorOutput, ProblemItem, SOPDocument
from campuscare.providers.base import LLMProvider


class EvaluatorAgent:
    """Scores each rubric line and lists weak chapters (Python computes totals)."""

    def __init__(self, provider: LLMProvider) -> None:
        """Store the injected LLMProvider."""
        self.provider = provider
        self.system_prompt = load_prompt("evaluator")

    def run(
        self, sop: SOPDocument, problems: list[ProblemItem]
    ) -> EvaluatorOutput:
        """Score the 7 rubric categories based on the SOP and reported problems."""
        user_prompt = json.dumps(
            {
                "sop": sop.model_dump(),
                "problems": [p.model_dump() for p in problems],
            },
            indent=2,
        )
        return invoke_with_retries(
            self.provider,
            task="evaluator",
            system=self.system_prompt,
            user=user_prompt,
            schema=EvaluatorOutput,
            context={"sop": sop, "problems": problems},
        )
