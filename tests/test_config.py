"""Tests for college configuration loading and strict validation."""

import socket
from pathlib import Path

import pytest
import yaml

from campuscare.config import load_college_config
from campuscare.errors import ConfigError


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block all outbound socket connections during tests."""

    def _deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", _deny_network)


def test_load_default_college_config() -> None:
    """Verify the default synthetic configs/college.yaml loads cleanly."""
    cfg = load_college_config(Path("configs/college.yaml"))
    assert cfg.college.name == "Sunrise Valley College (Synthetic)"
    assert cfg.college.has_hostel is True
    assert cfg.contacts.counsellor.phone == "DEMO-0001"
    assert cfg.national_contacts == ["SRC-005", "SRC-006"]
    assert cfg.settings.pass_mark == 85
    assert cfg.settings.max_revisions == 3
    assert cfg.mock.scenario == "needs_one_fix"


def test_missing_config_field_names_the_field(tmp_path: Path) -> None:
    """Test #9: missing a required config field stops and names the field."""
    raw = yaml.safe_load(Path("configs/college.yaml").read_text(encoding="utf-8"))
    del raw["contacts"]["counsellor"]
    bad_file = tmp_path / "missing_counsellor.yaml"
    bad_file.write_text(yaml.safe_dump(raw), encoding="utf-8")

    with pytest.raises(ConfigError) as exc_info:
        load_college_config(bad_file)

    assert "contacts.counsellor" in exc_info.value.message


def test_missing_settings_field_does_not_guess_default(tmp_path: Path) -> None:
    """Verify omitted required settings fields raise ConfigError naming the field."""
    raw = yaml.safe_load(Path("configs/college.yaml").read_text(encoding="utf-8"))
    del raw["settings"]["pass_mark"]
    bad_file = tmp_path / "missing_pass_mark.yaml"
    bad_file.write_text(yaml.safe_dump(raw), encoding="utf-8")

    with pytest.raises(ConfigError) as exc_info:
        load_college_config(bad_file)

    assert "settings.pass_mark" in exc_info.value.message


def test_missing_config_file_raises_clear_error(tmp_path: Path) -> None:
    """Verify a non-existent config path fails with ConfigError."""
    with pytest.raises(ConfigError) as exc_info:
        load_college_config(tmp_path / "does_not_exist.yaml")

    assert exc_info.value.code == "CONFIG_NOT_FOUND"
