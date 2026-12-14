"""Typer command-line interface delegating all operations to campuscare/service.py."""

from pathlib import Path
from typing import Optional

import typer

from campuscare.config import DEFAULT_CONFIG_PATH
from campuscare.errors import CampusCareError
from campuscare.evidence import DEFAULT_SOURCES_PATH
from campuscare.service import (
    DEFAULT_OUTPUTS_DIR,
    evaluate_sop_file,
    export_sop_file,
    revise_sop_file,
    run_pipeline,
    validate_sop_file,
)

app = typer.Typer(
    name="campuscare",
    help="CampusCare AI: generate, validate, evaluate, revise, and export a college Crisis Response SOP.",
    no_args_is_help=True,
)


def _exit_with_error(exc: CampusCareError) -> None:
    """Print structured plain-English error and exit with code 2."""
    typer.echo(f"Error [{exc.code}]: {exc.message}")
    typer.echo(f"Fix: {exc.fix}")
    raise typer.Exit(code=2)


@app.command()
def generate(
    provider: str = typer.Option(
        "mock",
        "--provider",
        help="AI provider to use: mock or openai.",
    ),
    config: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to college YAML configuration file.",
    ),
    outputs_dir: Path = typer.Option(
        DEFAULT_OUTPUTS_DIR,
        "--outputs-dir",
        help="Root directory where run outputs are written.",
    ),
    sources: Path = typer.Option(
        DEFAULT_SOURCES_PATH,
        "--sources",
        help="Path to data/sources.yaml.",
    ),
    scenario: Optional[str] = typer.Option(
        None,
        "--scenario",
        help="Optional mock scenario override (pass_first_time | needs_one_fix | never_safe).",
    ),
) -> None:
    """Generate a 12-chapter SOP, check safety/sources, score, revise, and export files."""
    try:
        result = run_pipeline(
            provider_name=provider,
            config_path=config,
            sources_path=sources,
            outputs_root=outputs_dir,
            scenario_override=scenario,
        )
    except CampusCareError as exc:
        _exit_with_error(exc)
        return

    typer.echo(f"Run ID: {result.run_id}")
    typer.echo(f"Output folder: {result.output_dir}")
    typer.echo(f"Status: {result.status.status}")
    typer.echo(f"Score: {result.evaluation.total_marks}/{result.evaluation.max_marks}")
    typer.echo(f"Decision: {result.evaluation.decision}")
    typer.echo(f"Revision cycles: {result.status.revision_count}")
    if result.evaluation.demo_label:
        typer.echo(f"Note: {result.evaluation.demo_label}")
    if result.evaluation.unverified_sources_label:
        typer.echo(f"Notice: {result.evaluation.unverified_sources_label}")
    if result.pdf_error:
        typer.echo(f"PDF warning: {result.pdf_error}")

    if not result.evaluation.passed:
        raise typer.Exit(code=1)
    raise typer.Exit(code=0)


@app.command()
def validate(
    input_file: Path = typer.Option(
        ...,
        "--input",
        help="Path to an existing sop.json file.",
    ),
    config: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to college YAML configuration file.",
    ),
    sources: Path = typer.Option(
        DEFAULT_SOURCES_PATH,
        "--sources",
        help="Path to data/sources.yaml.",
    ),
) -> None:
    """Validate an existing sop.json against safety gates and code checks."""
    try:
        report = validate_sop_file(
            input_path=input_file,
            config_path=config,
            sources_path=sources,
        )
    except CampusCareError as exc:
        _exit_with_error(exc)
        return

    typer.echo(f"Validation passed: {report.passed}")
    typer.echo(
        f"Issues: critical={report.critical_count}, major={report.major_count}, minor={report.minor_count}"
    )
    for gate in report.gate_failures:
        typer.echo(f"Safety gate: {gate}")
    for blocker in report.validation_blockers:
        typer.echo(f"Blocker: {blocker}")

    raise typer.Exit(code=0 if report.passed else 1)


@app.command()
def evaluate(
    input_file: Path = typer.Option(
        ...,
        "--input",
        help="Path to an existing sop.json file.",
    ),
    provider: str = typer.Option(
        "mock",
        "--provider",
        help="AI provider to use: mock or openai.",
    ),
    config: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to college YAML configuration file.",
    ),
    sources: Path = typer.Option(
        DEFAULT_SOURCES_PATH,
        "--sources",
        help="Path to data/sources.yaml.",
    ),
) -> None:
    """Score an existing sop.json out of 100 and check safety gates."""
    try:
        report = evaluate_sop_file(
            input_path=input_file,
            provider_name=provider,
            config_path=config,
            sources_path=sources,
        )
    except CampusCareError as exc:
        _exit_with_error(exc)
        return

    typer.echo(f"Score: {report.total_marks}/{report.max_marks} ({report.band})")
    typer.echo(f"Decision: {report.decision}")
    if report.demo_label:
        typer.echo(f"Note: {report.demo_label}")
    if report.unverified_sources_label:
        typer.echo(f"Notice: {report.unverified_sources_label}")

    raise typer.Exit(code=0 if report.passed else 1)


@app.command()
def revise(
    input_file: Path = typer.Option(
        ...,
        "--input",
        help="Path to an existing sop.json file.",
    ),
    provider: str = typer.Option(
        "mock",
        "--provider",
        help="AI provider to use: mock or openai.",
    ),
    config: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to college YAML configuration file.",
    ),
    sources: Path = typer.Option(
        DEFAULT_SOURCES_PATH,
        "--sources",
        help="Path to data/sources.yaml.",
    ),
) -> None:
    """Revise weak chapters of an existing sop.json file."""
    try:
        _, targets = revise_sop_file(
            input_path=input_file,
            provider_name=provider,
            config_path=config,
            sources_path=sources,
        )
    except CampusCareError as exc:
        _exit_with_error(exc)
        return

    if not targets:
        typer.echo("No weak chapters found; no revision needed.")
    else:
        typer.echo(f"Revised chapters: {targets}")
    raise typer.Exit(code=0)


@app.command()
def export(
    input_file: Path = typer.Option(
        ...,
        "--input",
        help="Path to an existing sop.json file.",
    ),
    fmt: str = typer.Option(
        "pdf",
        "--format",
        help="Export format: pdf, md, or json.",
    ),
    config: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to college YAML configuration file.",
    ),
    sources: Path = typer.Option(
        DEFAULT_SOURCES_PATH,
        "--sources",
        help="Path to data/sources.yaml.",
    ),
) -> None:
    """Export an existing sop.json file to pdf, md, or json."""
    try:
        out_path = export_sop_file(
            input_path=input_file,
            fmt=fmt,
            config_path=config,
            sources_path=sources,
        )
    except CampusCareError as exc:
        _exit_with_error(exc)
        return

    typer.echo(f"Exported: {out_path}")
    raise typer.Exit(code=0)


def main() -> None:
    """Invoke the Typer CLI application."""
    app()
