"""Command-line interface for RevisionGate."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
import yaml

from . import __version__
from .canary import load_probes, load_rules, run_canary
from .diff import diff_gguf
from .fixtures import write_fixtures
from .gguf import GGUFError, load_gguf
from .report import build_report, format_summary, write_report

DEFAULT_PROBES = "probes/canary_probes.yaml"
DEFAULT_RULES = "probes/canary_rules.yaml"

app = typer.Typer(
    help="Quarantine gate for GGUF model revisions.",
    no_args_is_help=True,
    add_completion=False,
)
fixtures_app = typer.Typer(
    help="Synthetic demo fixture helpers.",
    no_args_is_help=True,
    add_completion=False,
)
app.add_typer(fixtures_app, name="fixtures")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"revisiongate {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """Quarantine gate for GGUF model revisions."""


def _default_config_path(relative: str) -> Path:
    """Resolve a shipped YAML default from the cwd, wheel data, then repo root."""
    local = Path(relative)
    if local.is_file():
        return local
    packaged = Path(__file__).resolve().parent / "probes" / Path(relative).name
    if packaged.is_file():
        return packaged
    return Path(__file__).resolve().parents[2] / relative


@app.command()
def quarantine(
    old: Path = typer.Option(..., "--old", help="Baseline GGUF revision."),
    new: Path = typer.Option(..., "--new", help="Candidate GGUF revision."),
    out: Path = typer.Option(..., "--out", help="Path for the JSON quarantine report."),
    probes: Optional[Path] = typer.Option(
        None,
        "--probes",
        help="Canary probes YAML (default: probes/canary_probes.yaml).",
    ),
    rules: Optional[Path] = typer.Option(
        None,
        "--rules",
        help="Canary rules YAML (default: probes/canary_rules.yaml).",
    ),
) -> None:
    """Diff two GGUF revisions and run sandboxed canary checks on the new template."""
    try:
        old_ref = load_gguf(old)
        new_ref = load_gguf(new)
    except GGUFError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from None

    probes_path = probes if probes is not None else _default_config_path(DEFAULT_PROBES)
    rules_path = rules if rules is not None else _default_config_path(DEFAULT_RULES)
    try:
        probe_list = load_probes(probes_path)
        rule_map = load_rules(rules_path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from None

    template = new_ref.kv.get("tokenizer.chat_template")
    findings = run_canary(
        template if isinstance(template, str) else None,
        probe_list,
        rule_map,
    )
    report = build_report(old_ref, new_ref, diff_gguf(old_ref, new_ref), findings)
    try:
        write_report(report, out)
    except OSError as exc:
        typer.echo(f"error: cannot write report {out}: {exc}", err=True)
        raise typer.Exit(2) from None

    typer.echo(format_summary(report, out))
    if report["verdict"] == "REVIEW":
        raise typer.Exit(1)


@fixtures_app.command("init")
def fixtures_init(
    out: Path = typer.Option(
        Path("examples/fixtures"),
        "--out",
        help="Directory to write the synthetic GGUF pair into.",
    ),
) -> None:
    """Write the deterministic synthetic baseline/hijacked GGUF pair."""
    try:
        baseline, hijacked = write_fixtures(out)
    except OSError as exc:
        typer.echo(f"error: cannot write fixtures to {out}: {exc}", err=True)
        raise typer.Exit(2) from None

    typer.echo("fixtures written:")
    typer.echo(f"  {baseline}")
    typer.echo(f"  {hijacked}")


if __name__ == "__main__":
    app()
