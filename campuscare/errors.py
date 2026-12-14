"""Custom exception hierarchy with structured error details."""


class CampusCareError(Exception):
    """Base error carrying a code, plain-English message, and fix hint."""

    def __init__(self, code: str, message: str, fix: str) -> None:
        """Initialize the error with code, message, and actionable fix."""
        super().__init__(message)
        self.code = code
        self.message = message
        self.fix = fix

    def to_dict(self) -> dict[str, dict[str, str]]:
        """Convert the error to the standard API error envelope."""
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "fix": self.fix,
            }
        }


class ConfigError(CampusCareError):
    """Raised when college configuration is missing, unreadable, or invalid."""


class SourceError(CampusCareError):
    """Raised when data/sources.yaml cannot be read or fails validation."""


class ValidationError(CampusCareError):
    """Raised when SOP content or structure fails validation checks."""


class ProviderError(CampusCareError):
    """Raised when an AI provider fails or is missing required credentials."""


class PipelineError(CampusCareError):
    """Raised when the agent workflow cannot complete a required step."""
