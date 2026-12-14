"""Tests for data/sources.yaml loading, CHECK nulls, and lookup checks."""

import socket
from pathlib import Path

import pytest

from campuscare.errors import SourceError
from campuscare.evidence import SourceRegistry, load_sources


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block all outbound socket connections during tests."""

    def _deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", _deny_network)


def test_load_official_sources_and_unverified_defaults() -> None:
    """Verify all 7 sources load and start with verified_by_human: false."""
    registry = load_sources(Path("data/sources.yaml"))
    ids = [entry.id for entry in registry.entries]
    assert ids == [
        "SRC-001",
        "SRC-002",
        "SRC-003",
        "SRC-004",
        "SRC-005",
        "SRC-006",
        "SRC-007",
    ]
    assert all(entry.verified_by_human is False for entry in registry.entries)
    assert registry.all_verified() is False


def test_check_fields_are_kept_null_and_draft_marked() -> None:
    """Verify unverified CHECK values remain null and SRC-004 has status draft."""
    registry = load_sources(Path("data/sources.yaml"))
    assert registry.get_source("SRC-003").page is None
    assert registry.get_source("SRC-004").provision is None
    assert registry.get_source("SRC-004").page is None
    assert registry.is_draft("SRC-004") is True
    assert registry.get_source("SRC-005").date is None
    assert registry.get_source("SRC-006").date is None
    assert registry.get_source("SRC-007").provision is None
    assert registry.get_source("SRC-007").page is None


def test_national_helpline_numbers_come_from_sources() -> None:
    """Verify raw registry values remain recorded without treating them as approved."""
    registry = load_sources(Path("data/sources.yaml"))
    assert registry.get_phone("SRC-005") == "112"
    assert registry.get_phone("SRC-006") == "14416"
    assert registry.get_phone("SRC-001") is None
    assert registry.get_verified_phone("SRC-005") is None
    assert registry.get_verified_phone("SRC-006") is None


def test_verified_phone_requires_active_human_verified_source() -> None:
    """Only active sources explicitly verified by a person expose a phone for use."""
    registry = load_sources(Path("data/sources.yaml"))
    entries = [
        entry.model_copy(update={"verified_by_human": True})
        if entry.id == "SRC-005"
        else entry
        for entry in registry.entries
    ]
    verified_registry = SourceRegistry(entries)
    assert verified_registry.get_verified_phone("SRC-005") == "112"

    inactive_entries = [
        entry.model_copy(update={"status": "draft"})
        if entry.id == "SRC-005"
        else entry
        for entry in entries
    ]
    assert SourceRegistry(inactive_entries).get_verified_phone("SRC-005") is None


def test_unknown_source_id_raises_source_error() -> None:
    """Verify unknown source IDs are rejected."""
    registry = load_sources(Path("data/sources.yaml"))
    assert registry.has_source("SRC-999") is False
    with pytest.raises(SourceError) as exc_info:
        registry.get_source("SRC-999")
    assert exc_info.value.code == "UNKNOWN_SOURCE_ID"
