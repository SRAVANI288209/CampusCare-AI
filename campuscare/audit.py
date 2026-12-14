"""Audit logging helper that records pipeline steps without storing secrets."""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from campuscare.models import AuditEntry


def short_text_hash(text: str) -> str:
    """Return the first 12 characters of the SHA-256 hash of text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


class AuditLogger:
    """Collects AuditEntry events for a single run and writes audit_log.json."""

    def __init__(self) -> None:
        """Initialize an empty in-memory audit log."""
        self._entries: list[AuditEntry] = []

    @property
    def entries(self) -> list[AuditEntry]:
        """Return a copy of all recorded audit entries."""
        return list(self._entries)

    def record(
        self,
        *,
        step: str,
        agent: str,
        provider: str,
        try_number: int,
        result: str,
        payload_text: str,
    ) -> AuditEntry:
        """Append one sanitized audit entry with UTC timestamp and text hash."""
        entry = AuditEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            step=step,
            agent=agent,
            provider=provider,
            try_number=try_number,
            result=result,
            text_hash=short_text_hash(payload_text),
        )
        self._entries.append(entry)
        return entry

    def write(self, output_dir: Path) -> Path:
        """Write all recorded audit entries to output_dir/audit_log.json."""
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / "audit_log.json"
        data = [entry.model_dump() for entry in self._entries]
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return path
