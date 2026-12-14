"""Tests for the Typer CLI commands and exit codes (0, 1, 2)."""

import json
import socket
from pathlib import Path

import pytest
from typer.testing import CliRunner

from campuscare.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block all outbound socket connections during tests."""

    def _deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", _deny_network)


def test_cli_help_lists_all_commands() -> None:
    """Verify --help displays generate, validate, evaluate, revise, and export."""
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for cmd in ("generate", "validate", "evaluate", "revise", "export"):
        assert cmd in result.output
    for cmd in ("generate", "evaluate", "revise"):
        command_help = runner.invoke(app, [cmd, "--help"])
        assert command_help.exit_code == 0
        assert "mock or openai" in command_help.output


def test_cli_generate_validate_evaluate_revise_export_flow(tmp_path: Path) -> None:
    """Verify all CLI commands work end-to-end in offline mock mode."""
    gen_res = runner.invoke(
        app,
        [
            "generate",
            "--provider",
            "mock",
            "--config",
            "configs/college.yaml",
            "--outputs-dir",
            str(tmp_path),
        ],
    )
    assert gen_res.exit_code == 0
    assert "Ready for human review" in gen_res.output

    run_dirs = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(run_dirs) == 1
    sop_json = run_dirs[0] / "sop.json"
    assert sop_json.exists()

    val_res = runner.invoke(app, ["validate", "--input", str(sop_json)])
    assert val_res.exit_code == 0
    assert "Validation passed: True" in val_res.output

    eval_res = runner.invoke(
        app, ["evaluate", "--input", str(sop_json), "--provider", "mock"]
    )
    assert eval_res.exit_code == 0
    assert "Ready for human review" in eval_res.output

    rev_res = runner.invoke(
        app, ["revise", "--input", str(sop_json), "--provider", "mock"]
    )
    assert rev_res.exit_code == 0

    for fmt, expected_file in (
        ("pdf", "crisis_response_sop.pdf"),
        ("md", "sop.md"),
        ("json", "sop.json"),
    ):
        exp_res = runner.invoke(
            app, ["export", "--input", str(sop_json), "--format", fmt]
        )
        assert exp_res.exit_code == 0
        assert (run_dirs[0] / expected_file).exists()


def test_cli_exit_codes_for_stopped_check_and_bad_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify exit code 1 when stopped by checks and exit code 2 on bad input/missing key."""
    # Exit code 1: never_safe scenario stops on Safety Gate 2
    stop_res = runner.invoke(
        app,
        [
            "generate",
            "--provider",
            "mock",
            "--config",
            "configs/college.yaml",
            "--outputs-dir",
            str(tmp_path),
            "--scenario",
            "never_safe",
        ],
    )
    assert stop_res.exit_code == 1
    assert "Stopped: a person must check" in stop_res.output

    # Exit code 1: validate fails on tampered sop.json with unknown source ID
    run_dirs = [p for p in tmp_path.iterdir() if p.is_dir()]
    sop_file = run_dirs[0] / "sop.json"
    bad_val = runner.invoke(app, ["validate", "--input", str(sop_file)])
    assert bad_val.exit_code == 1

    # Exit code 2: missing OpenAI key
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    repo_root = Path(__file__).resolve().parent.parent
    monkeypatch.chdir(tmp_path)
    no_key_res = runner.invoke(
        app,
        [
            "generate",
            "--provider",
            "openai",
            "--config",
            str(repo_root / "configs/college.yaml"),
            "--sources",
            str(repo_root / "data/sources.yaml"),
            "--outputs-dir",
            str(tmp_path),
        ],
    )
    assert no_key_res.exit_code == 2
    assert "No OpenAI key found" in no_key_res.output

    # Exit code 2: missing config file
    missing_cfg = runner.invoke(
        app,
        ["generate", "--provider", "mock", "--config", str(tmp_path / "missing.yaml")],
    )
    assert missing_cfg.exit_code == 2

    # Exit code 2: unsupported export format
    bad_fmt = runner.invoke(
        app,
        [
            "export",
            "--input",
            str(sop_file),
            "--format",
            "docx",
            "--config",
            str(Path(__file__).resolve().parent.parent / "configs/college.yaml"),
            "--sources",
            str(Path(__file__).resolve().parent.parent / "data/sources.yaml"),
        ],
    )
    assert bad_fmt.exit_code == 2
