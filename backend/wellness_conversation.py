"""Optional, consent-gated supportive conversation that cannot classify risk."""

import logging
import os

from openai import APIError, OpenAI

from backend.platform_safety import SafetyAssessment

logger = logging.getLogger(__name__)
_TIMEOUT_SECONDS = 5.0
_MAX_RESPONSE_CHARACTERS = 1200


def supportive_response(
    concern: str,
    subject: str,
    assessment: SafetyAssessment,
    *,
    external_processing_consent: bool,
) -> tuple[str, str]:
    """Return deterministic guidance plus optional consented LLM support."""
    if assessment.immediate_instructions:
        return assessment.response, "deterministic_emergency"
    if assessment.level != "low":
        return assessment.response, "deterministic_safety"
    if (
        not external_processing_consent
        or os.getenv("WELLNESS_LLM_ENABLED", "").lower() != "true"
        or not os.getenv("OPENAI_API_KEY", "").strip()
    ):
        return assessment.response, "deterministic"

    client = OpenAI(
        api_key=os.environ["OPENAI_API_KEY"],
        timeout=_TIMEOUT_SECONDS,
        max_retries=0,
    )
    try:
        completion = client.chat.completions.create(
            model=os.getenv("WELLNESS_LLM_MODEL", os.getenv("OPENAI_MODEL", "gpt-4o-mini")),
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Offer brief, warm, non-judgmental emotional support and one "
                        "practical next step. Do not diagnose, assess severity, claim "
                        "to contact anyone, or replace a qualified professional. "
                        "Do not contradict the deterministic safety guidance that "
                        "CampusCare will display separately."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Concern about {subject}: {concern}",
                },
            ],
            max_tokens=180,
        )
        content = completion.choices[0].message.content
        if not content or not content.strip():
            raise ValueError("Wellness language model returned an empty response.")
    except (APIError, TimeoutError, ValueError) as exc:
        logger.warning("Wellness conversation provider failed: %s", type(exc).__name__)
        return assessment.response, "llm_failed_deterministic_fallback"

    return (
        assessment.response + "\n\n" + content.strip()[:_MAX_RESPONSE_CHARACTERS],
        "llm_supportive",
    )
