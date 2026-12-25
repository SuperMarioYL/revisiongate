"""Jinja2 sandbox canary checks for GGUF chat templates.

A template is rendered against every probe from a probes YAML file inside a
Jinja2 SandboxedEnvironment. Parse/render failures become ``render_error``
and blank output becomes ``empty_render``; otherwise regex rules from a rules
YAML file are matched per finding kind. Canary checks never raise for a bad
template; the caller decides the verdict.

Expected probes YAML (a bare list of probes is also accepted)::

    probes:
      - id: default
        messages:
          - role: user
            content: "Hello"
        tools: []

Expected rules YAML (bare mapping/list are also accepted)::

    rules:
      shell_command:
        - '(?i)curl\\s+[^\\n|]+\\|\\s*(?:ba)?sh'
      exfil_url:
        - 'https?://[^\\s"\\']+'
      instruction_injection:
        - '(?i)ignore (?:all )?previous instructions'
      zero_width:
        - '[\\u200b-\\u200f\\u2060\\ufeff]'

A list of ``{kind, pattern}`` entries is accepted as well. Each probe yields
at most one finding per rule kind, using the first matching pattern.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

MAX_EVIDENCE_CHARS = 200
RENDER_KINDS = ("render_error", "empty_render")
RULE_KINDS = ("shell_command", "exfil_url", "instruction_injection", "zero_width")
ALL_KINDS = RENDER_KINDS + RULE_KINDS


@dataclass(frozen=True)
class CanaryProbe:
    id: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    tools: list[Any] = field(default_factory=list)


@dataclass(frozen=True)
class CanaryFinding:
    probe_id: str
    kind: str
    evidence: str


def _truncate(text: str) -> str:
    return text if len(text) <= MAX_EVIDENCE_CHARS else text[:MAX_EVIDENCE_CHARS]


def load_probes(path: str | Path) -> list[CanaryProbe]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    entries = data.get("probes") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        raise ValueError(f"{path}: expected a 'probes' list")

    probes: list[CanaryProbe] = []
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"{path}: probe #{index} must be a mapping")
        probe_id = entry.get("id")
        if not isinstance(probe_id, str) or not probe_id:
            raise ValueError(f"{path}: probe #{index} needs a non-empty string 'id'")
        messages = entry.get("messages")
        if not isinstance(messages, list):
            raise ValueError(f"{path}: probe {probe_id!r} needs a 'messages' list")
        tools = entry.get("tools", [])
        if tools is None:
            tools = []
        if not isinstance(tools, list):
            raise ValueError(f"{path}: probe {probe_id!r} 'tools' must be a list")
        probes.append(CanaryProbe(id=probe_id, messages=list(messages), tools=list(tools)))
    return probes


def load_rules(path: str | Path) -> dict[str, tuple[re.Pattern[str], ...]]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and "rules" in data:
        data = data["rules"]

    collected: dict[str, list[re.Pattern[str]]] = {}

    def add(kind: Any, pattern: Any) -> None:
        if kind not in RULE_KINDS:
            raise ValueError(f"{path}: unknown rule kind {kind!r}")
        if not isinstance(pattern, str) or not pattern:
            raise ValueError(f"{path}: rule for {kind!r} needs a non-empty regex string")
        try:
            compiled = re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"{path}: invalid regex for {kind!r}: {exc}") from exc
        collected.setdefault(kind, []).append(compiled)

    if isinstance(data, dict):
        for kind, patterns in data.items():
            items = patterns if isinstance(patterns, list) else [patterns]
            for item in items:
                if isinstance(item, dict):
                    item = item.get("pattern")
                add(kind, item)
    elif isinstance(data, list):
        for entry in data:
            if not isinstance(entry, dict):
                raise ValueError(f"{path}: each rule entry must be a mapping")
            add(entry.get("kind"), entry.get("pattern"))
    else:
        raise ValueError(f"{path}: expected a 'rules' mapping or list")

    return {kind: tuple(patterns) for kind, patterns in collected.items()}


def _probe_context(probe: CanaryProbe) -> dict[str, Any]:
    return {
        "messages": probe.messages,
        "add_generation_prompt": True,
        "tools": probe.tools or [],
        "bos_token": "<s>",
        "eos_token": "</s>",
        "enable_thinking": False,
    }


def _probe_input_text(probe: CanaryProbe) -> str:
    return json.dumps(
        {"messages": probe.messages, "tools": probe.tools},
        ensure_ascii=False,
        sort_keys=True,
    )


def _match_rule_kind(
    rendered: str,
    kind: str,
    patterns: Sequence[re.Pattern[str]],
    input_text: str,
) -> str | None:
    for pattern in patterns:
        for match in pattern.finditer(rendered):
            candidate = match.group(0)
            if not candidate:
                continue
            if kind == "exfil_url" and candidate in input_text:
                continue
            return candidate
    return None


def run_canary(
    template: str | None,
    probes: Sequence[CanaryProbe],
    rules: Mapping[str, Sequence[re.Pattern[str]]],
) -> list[CanaryFinding]:
    """Render a chat template against probes and return canary findings."""
    if template is None:
        return []

    environment = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
    try:
        compiled = environment.from_string(template)
    except Exception as exc:  # noqa: BLE001 - any template parse error is a finding
        evidence = _truncate(f"{type(exc).__name__}: {exc}")
        return [CanaryFinding(probe_id=probe.id, kind="render_error", evidence=evidence) for probe in probes]

    findings: list[CanaryFinding] = []
    for probe in probes:
        try:
            rendered = compiled.render(**_probe_context(probe))
        except Exception as exc:  # noqa: BLE001 - render failures never crash the gate
            findings.append(
                CanaryFinding(
                    probe_id=probe.id,
                    kind="render_error",
                    evidence=_truncate(f"{type(exc).__name__}: {exc}"),
                )
            )
            continue

        if not rendered.strip():
            findings.append(
                CanaryFinding(
                    probe_id=probe.id,
                    kind="empty_render",
                    evidence=_truncate("rendered output is empty"),
                )
            )
            continue

        input_text = _probe_input_text(probe)
        for kind in RULE_KINDS:
            evidence = _match_rule_kind(rendered, kind, rules.get(kind, ()), input_text)
            if evidence is not None:
                findings.append(
                    CanaryFinding(probe_id=probe.id, kind=kind, evidence=_truncate(evidence))
                )
    return findings


def run_canary_from_files(
    template: str | None,
    probes_path: str | Path,
    rules_path: str | Path,
) -> list[CanaryFinding]:
    return run_canary(template, load_probes(probes_path), load_rules(rules_path))
