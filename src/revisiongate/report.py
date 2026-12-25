"""Quarantine report assembly, verdict rules and JSON serialization."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from .canary import CanaryFinding
from .diff import DiffResult
from .gguf import GGUFRef

SCHEMA_VERSION = "1"
PASS = "PASS"
REVIEW = "REVIEW"


def compute_verdict(
    diff: DiffResult, findings: Sequence[CanaryFinding]
) -> tuple[str, list[str]]:
    """Return (verdict, reasons) from the deterministic review rules."""
    reasons: list[str] = []
    if not diff.weights_identical:
        reasons.append("weights_changed")
    if diff.template_changed:
        reasons.append("template_changed")
    if diff.stop_tokens_changed:
        reasons.append("stop_tokens_changed")
    if diff.tool_metadata_changed:
        reasons.append("tool_metadata_changed")
    if findings:
        reasons.append("canary_findings_present")
    return (REVIEW if reasons else PASS), reasons


def build_report(
    old: GGUFRef,
    new: GGUFRef,
    diff: DiffResult,
    findings: Sequence[CanaryFinding],
    *,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Assemble the JSON-serializable QuarantineReport document."""
    verdict, reasons = compute_verdict(diff, findings)
    if generated_at is None:
        generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "old": {"path": old.path, "sha256": old.sha256},
        "new": {"path": new.path, "sha256": new.sha256},
        "weights_identical": diff.weights_identical,
        "tensor_diffs": [asdict(entry) for entry in diff.tensor_diffs],
        "metadata_diff": [asdict(entry) for entry in diff.metadata_diff],
        "template_changed": diff.template_changed,
        "stop_tokens_changed": diff.stop_tokens_changed,
        "tool_metadata_changed": diff.tool_metadata_changed,
        "canary_findings": [asdict(finding) for finding in findings],
        "verdict": verdict,
        "verdict_reasons": reasons,
    }


def write_report(report: dict[str, Any], path: str | Path) -> Path:
    """Write the report as pretty-printed UTF-8 JSON and return the path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def format_summary(report: dict[str, Any], report_path: str | Path | None = None) -> str:
    """Render a compact human-readable summary of the report."""
    lines = ["RevisionGate quarantine"]
    lines.append(f"old: {report['old']['path']}")
    lines.append(f"new: {report['new']['path']}")
    lines.append(f"weights_identical: {str(report['weights_identical']).lower()}")
    lines.append(f"template_changed: {str(report['template_changed']).lower()}")
    lines.append(f"stop_tokens_changed: {str(report['stop_tokens_changed']).lower()}")
    lines.append(f"tool_metadata_changed: {str(report['tool_metadata_changed']).lower()}")

    metadata_diff = report["metadata_diff"]
    lines.append(f"metadata_diff: {len(metadata_diff)}")
    for entry in metadata_diff:
        marker = " [protected]" if entry["protected"] else ""
        lines.append(f"  {entry['change']}{marker} {entry['key']}")

    tensor_diffs = report["tensor_diffs"]
    lines.append(f"tensor_diffs: {len(tensor_diffs)}")
    for entry in tensor_diffs:
        lines.append(f"  {entry['change']} {entry['name']}")

    findings = report["canary_findings"]
    lines.append(f"canary_findings: {len(findings)}")
    for finding in findings:
        evidence = finding["evidence"].replace("\n", "\\n")
        lines.append(f"  {finding['probe_id']}: {finding['kind']}: {evidence}")

    lines.append(f"verdict: {report['verdict']}")
    reasons = ", ".join(report["verdict_reasons"]) or "none"
    lines.append(f"verdict_reasons: {reasons}")
    if report_path is not None:
        lines.append(f"report: {report_path}")
    return "\n".join(lines)
