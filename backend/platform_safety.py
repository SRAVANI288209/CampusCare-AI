"""Deterministic, non-diagnostic wellness safety triage."""

import re
from dataclasses import dataclass
from typing import Literal

ConcernLevel = Literal["low", "moderate", "high", "immediate"]
ConcernSubject = Literal["self", "other", "unsure"]

_IMMEDIATE_PATTERNS = (
    r"\b(?:right now|currently|this moment)\b.{0,50}\b(?:trying to hurt|hurting|suicide|kill myself|end my life)\b",
    r"\b(?:i|we)\s+(?:want|need|am thinking about|might)\s+(?:to\s+)?(?:hurt myself|kill myself|end my life)\b(?:.{0,30}\b(?:now|tonight|today|soon)\b)?",
    r"\b(?:overdose|taken too many|can't breathe|cannot breathe|unconscious|bleeding heavily)\b",
    r"\b(?:going to|about to|plan to)\b.{0,35}\b(?:kill myself|end my life|hurt myself|hurt them|kill them)\b",
    r"\b(?:has|is)\b.{0,20}\b(?:a weapon|unconscious|not breathing|seriously injured)\b",
)
_HIGH_PATTERNS = (
    r"\b(?:suicid(?:e|al)|self[- ]?harm|hurt myself|kill myself|end my life)\b",
    r"\b(?:hurt|harm|kill)\s+(?:someone|them|another person)\b",
    r"\b(?:unsafe|in danger|threatened|abused|assaulted)\b",
)
_MODERATE_PATTERNS = (
    r"\b(?:overwhelmed|panic|anxious|anxiety|depressed|hopeless|can't cope|cannot cope)\b",
    r"\b(?:not sleeping|not eating|isolated|bullying|harassment|distress)\b",
)


@dataclass(frozen=True)
class SafetyAssessment:
    """Deterministic guidance and escalation flags for one concern."""

    level: ConcernLevel
    category: str
    ask_safety_question: bool
    human_support_required: bool
    immediate_instructions: bool
    response: str


def assess_concern(text: str, subject: ConcernSubject) -> SafetyAssessment:
    """Apply deterministic safety rules; no model output can lower severity."""
    normalized = " ".join(text.lower().split())
    immediate = any(re.search(pattern, normalized) for pattern in _IMMEDIATE_PATTERNS)
    high = any(re.search(pattern, normalized) for pattern in _HIGH_PATTERNS)
    moderate = any(re.search(pattern, normalized) for pattern in _MODERATE_PATTERNS)

    if immediate:
        return SafetyAssessment(
            level="immediate",
            category="immediate_safety_concern",
            ask_safety_question=True,
            human_support_required=True,
            immediate_instructions=True,
            response=(
                "This may be an immediate emergency. Call India's emergency number "
                "112 now, or ask someone nearby to call. If it is safe, alert a "
                "trusted nearby person and move away from immediate danger. "
                "CampusCare has not contacted emergency services."
            ),
        )
    if high:
        return SafetyAssessment(
            level="high",
            category="safety_concern",
            ask_safety_question=True,
            human_support_required=True,
            immediate_instructions=False,
            response=(
                "I'm glad you told me. Are you or the other person in immediate "
                "danger right now, or unable to stay safe? If yes, call 112 now "
                "and alert a trusted nearby person if safe. Please connect with "
                "a verified campus support person; I cannot diagnose or replace "
                "human help."
            ),
        )
    if moderate:
        return SafetyAssessment(
            level="moderate",
            category="wellbeing_concern",
            ask_safety_question=True,
            human_support_required=True,
            immediate_instructions=False,
            response=(
                "That sounds difficult, and you deserve support. Are you safe "
                "right now? Consider contacting a verified campus counsellor or "
                "student-welfare responder. If there is immediate danger, call "
                "112. I can't diagnose, but I can help you think through one "
                "small next step."
            ),
        )

    about = "yourself" if subject == "self" else "the other person"
    return SafetyAssessment(
        level="low",
        category="general_wellbeing",
        ask_safety_question=True,
        human_support_required=False,
        immediate_instructions=False,
        response=(
            f"Thank you for sharing. Is {about} safe right now, and would you "
            "like help finding a verified campus support person? I can't diagnose, "
            "but I can listen and suggest practical next steps."
        ),
    )
