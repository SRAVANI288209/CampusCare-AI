"""Load and strictly validate college configuration YAML or dictionaries."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError as PydanticValidationError

from campuscare.errors import ConfigError
from campuscare.models import CollegeConfig

DEFAULT_CONFIG_PATH = Path("configs/college.yaml")


def _format_validation_error(exc: PydanticValidationError) -> str:
    """Format Pydantic validation errors with dotted field paths."""
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(item) for item in err.get("loc", ()))
        msg = err.get("msg", "invalid value")
        field_name = loc if loc else "root"
        parts.append(f"{field_name}: {msg}")
    return "; ".join(parts)


def validate_college_config(data: Any) -> CollegeConfig:
    """Validate raw configuration mapping into a CollegeConfig model."""
    if not isinstance(data, dict):
        raise ConfigError(
            code="CONFIG_INVALID_TYPE",
            message="College configuration must be a YAML mapping.",
            fix="Check configs/college.yaml and ensure it starts with key-value sections.",
        )
    try:
        return CollegeConfig.model_validate(data)
    except PydanticValidationError as exc:
        details = _format_validation_error(exc)
        raise ConfigError(
            code="CONFIG_MISSING_OR_INVALID",
            message=f"College configuration is missing or invalid ({details}).",
            fix="Provide every required field in configs/college.yaml without leaving blanks.",
        ) from exc


def load_college_config(path: Path | str = DEFAULT_CONFIG_PATH) -> CollegeConfig:
    """Read a YAML config file from disk and validate all required fields."""
    config_path = Path(path)
    if not config_path.exists():
        raise ConfigError(
            code="CONFIG_NOT_FOUND",
            message=f"Config file not found: {config_path}.",
            fix="Create configs/college.yaml or pass a valid --config path.",
        )
    try:
        raw_text = config_path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise ConfigError(
            code="CONFIG_YAML_ERROR",
            message=f"Could not parse YAML in {config_path}: {exc}.",
            fix="Fix the YAML syntax in the configuration file.",
        ) from exc
    return validate_college_config(data)
