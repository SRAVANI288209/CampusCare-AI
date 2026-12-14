"""Load and query the official source registry in data/sources.yaml."""

from pathlib import Path

import yaml
from pydantic import ValidationError as PydanticValidationError

from campuscare.errors import SourceError
from campuscare.models import SourceEntry

DEFAULT_SOURCES_PATH = Path("data/sources.yaml")


class SourceRegistry:
    """Read-only lookup registry over verified/unverified source entries."""

    def __init__(self, entries: list[SourceEntry]) -> None:
        """Index source entries by ID while preserving order."""
        self._entries = entries
        self._by_id: dict[str, SourceEntry] = {entry.id: entry for entry in entries}

    @property
    def entries(self) -> list[SourceEntry]:
        """Return all loaded source entries in file order."""
        return list(self._entries)

    def has_source(self, source_id: str) -> bool:
        """Return True if source_id exists in data/sources.yaml."""
        return source_id in self._by_id

    def get_source(self, source_id: str) -> SourceEntry:
        """Return the SourceEntry for source_id or raise SourceError."""
        entry = self._by_id.get(source_id)
        if entry is None:
            raise SourceError(
                code="UNKNOWN_SOURCE_ID",
                message=f"Source ID '{source_id}' does not exist in data/sources.yaml.",
                fix="Cite only source IDs defined in data/sources.yaml.",
            )
        return entry

    def is_draft(self, source_id: str) -> bool:
        """Return True if the cited source has status == 'draft'."""
        return self.get_source(source_id).status.lower() == "draft"

    def all_verified(self, source_ids: list[str] | None = None) -> bool:
        """Return True only when every specified (or all) sources are human-verified."""
        targets = (
            [self.get_source(sid) for sid in source_ids]
            if source_ids is not None
            else self._entries
        )
        return all(entry.verified_by_human for entry in targets)

    def get_phone(self, source_id: str) -> str | None:
        """Return the raw phone value recorded for a source, if any."""
        return self.get_source(source_id).phone

    def get_verified_phone(self, source_id: str) -> str | None:
        """Return an active source phone only after human verification."""
        entry = self.get_source(source_id)
        if (
            entry.status.lower() == "active"
            and entry.verified_by_human
            and entry.phone
            and entry.phone.strip()
        ):
            return entry.phone
        return None


def load_sources(path: Path | str = DEFAULT_SOURCES_PATH) -> SourceRegistry:
    """Load data/sources.yaml and validate each entry."""
    sources_path = Path(path)
    if not sources_path.exists():
        raise SourceError(
            code="SOURCES_NOT_FOUND",
            message=f"Source file not found: {sources_path}.",
            fix="Ensure data/sources.yaml exists in the project directory.",
        )
    try:
        raw = yaml.safe_load(sources_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SourceError(
            code="SOURCES_YAML_ERROR",
            message=f"Could not parse {sources_path}: {exc}.",
            fix="Fix YAML syntax in data/sources.yaml.",
        ) from exc

    if not isinstance(raw, dict) or not isinstance(raw.get("sources"), list):
        raise SourceError(
            code="SOURCES_INVALID_SHAPE",
            message="data/sources.yaml must contain a top-level 'sources' list.",
            fix="Add a 'sources:' list to data/sources.yaml.",
        )

    entries: list[SourceEntry] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw["sources"]):
        try:
            entry = SourceEntry.model_validate(item)
        except PydanticValidationError as exc:
            raise SourceError(
                code="SOURCES_ENTRY_INVALID",
                message=f"Invalid source entry at index {index}: {exc}.",
                fix="Check required fields for each entry in data/sources.yaml.",
            ) from exc
        if entry.id in seen_ids:
            raise SourceError(
                code="SOURCES_DUPLICATE_ID",
                message=f"Duplicate source ID '{entry.id}' in data/sources.yaml.",
                fix="Keep every source ID unique in data/sources.yaml.",
            )
        seen_ids.add(entry.id)
        entries.append(entry)

    return SourceRegistry(entries)
