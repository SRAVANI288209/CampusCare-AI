"""Student-facing non-diagnostic guidance based on the existing safety rules."""

import re
from typing import Any

from backend.platform_safety import assess_concern


def student_guidance(description: str) -> dict[str, Any]:
    """Adapt deterministic safety guidance without claiming SOP approval."""
    assessment = assess_concern(description, "other")
    immediate_language = re.search(
        r"\b(?:immediate danger|in danger right now|at immediate risk|"
        r"life[- ]threatening|serious(?:ly)? injured|weapon|not breathing|"
        r"unconscious|being attacked|being assaulted|being harmed|"
        r"currently.{0,40}(?:attacked|assaulted|harmed|hurt)|"
        r"(?:attacked|assaulted|harmed|hurt).{0,40}(?:right now|currently))\b",
        description.casefold(),
    )
    immediate = assessment.immediate_instructions or bool(immediate_language)
    if immediate:
        steps = [
            "Seek immediate human or emergency assistance now; do not wait for this tool.",
            "If it is safe, alert a trusted nearby person and move away from immediate danger.",
        ]
    elif assessment.level == "high":
        steps = [
            "Ask whether the person is in immediate danger or unable to stay safe.",
            "If there is immediate danger, seek immediate human or emergency assistance and alert a trusted nearby person if safe.",
            "Otherwise, connect them with a verified campus support person if one is available.",
        ]
    elif assessment.level == "moderate":
        steps = [
            "Check whether the person is safe right now.",
            "Consider contacting a verified campus counsellor or student-welfare responder if available.",
            "If there is immediate danger, seek immediate human or emergency assistance.",
        ]
    else:
        steps = [
            "Check whether the person is safe right now.",
            "Ask whether they would like help finding a verified campus support person.",
        ]
    return {
        "safety_level": "immediate" if immediate else assessment.level,
        "immediate_assistance_required": immediate,
        "steps": steps,
        "notice": (
            "This uses CampusCare's existing deterministic safety guidance only. "
            "No approved student-facing SOP is available, so this is not an approved SOP procedure."
        ),
        "diagnosis_notice": "This guidance does not diagnose a condition or establish why someone behaves this way.",
    }
