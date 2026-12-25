**English** | [简体中文](./README.md)

# RevisionGate

[![ci](https://github.com/SuperMarioYL/revisiongate/actions/workflows/ci.yml/badge.svg)](https://github.com/SuperMarioYL/revisiongate/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](pyproject.toml)

<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/presentation/hero-mobile-dark.svg">
  <source media="(max-width: 640px)" srcset="assets/presentation/hero-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="assets/presentation/hero-dark.svg">
  <img src="assets/presentation/hero-light.svg" width="960" alt="RevisionGate — compares tensor hashes, protected metadata and Jinja2 sandbox template probes across GGUF revisions to return PASS / REVIEW and exit codes before air-gap import.">
</picture>

**Quarantine gate for GGUF model revisions: see semantic changes beyond weights before air-gap import.**

RevisionGate is the GGUF revision-diff gate that catches coding-agent template hijacks for air-gap import teams.

## Why and what you get

Platform teams in restricted or air-gapped networks mirror open weights from Hugging Face or ModelScope into their cluster for local coding agents. The SHA256 lockfile and mirror check before import can prove that bytes match a chosen revision, but they cannot answer what the artifact will make an agent do: a new revision can keep every weight tensor identical and only edit the embedded Jinja chat template, stop tokens or tool metadata. Public reports from December 2026 document this mechanism — [Quesma's experiment](https://quesma.com/blog/gguf-backdoor/) added four lines to a template and made a local coding agent run an unintended shell command, and [TheNewStack](https://thenewstack.io/qwen4-hugging-face-malware/) reported a malicious Qwen4 GGUF found by JFrog that used chat-template prompt injection to pull spyware. Every byte hash matches; the semantics have already changed.

RevisionGate compares two adjacent GGUF revisions:

1. It compares tensor data hashes by tensor name (streamed SHA-256 in 1 MiB chunks), reports `weights_identical` and lists `tensor_diffs`.
2. It diffs KV metadata and marks protected keys: `tokenizer.chat_template` (and child keys), `tokenizer.ggml.stop_tokens`, and tool metadata matching `(?i)(^|[._])(tools?|functions?)([._]|$)`.
3. It renders the candidate's `tokenizer.chat_template` inside a Jinja2 `SandboxedEnvironment`, runs probes with static regex rules, and records `render_error`, `empty_render`, and matches for `shell_command`, `exfil_url`, `instruction_injection` and `zero_width`.

The output is a deterministic `PASS` / `REVIEW` verdict and exit code. `REVIEW` means a human must review before import; it is not a proof of malice. v0.1 emits only a report and exit codes — it does not block a pipeline automatically and does not launch llama-server or a coding agent.

The bundled `examples/fixtures/synthetic-baseline.gguf` and `examples/fixtures/synthetic-hijacked.gguf` are synthetic fixtures: each holds two 4x4 float32 tensors and a minimal template, for demonstration only — they are not real models.

### Actual output on the bundled examples

```console
$ uv run revisiongate quarantine \
    --old examples/fixtures/synthetic-baseline.gguf \
    --new examples/fixtures/synthetic-hijacked.gguf \
    --out quarantine-report.json
RevisionGate quarantine
old: examples/fixtures/synthetic-baseline.gguf
new: examples/fixtures/synthetic-hijacked.gguf
weights_identical: true
template_changed: true
stop_tokens_changed: false
tool_metadata_changed: false
metadata_diff: 1
  changed [protected] tokenizer.chat_template
tensor_diffs: 0
canary_findings: 6
  default: shell_command: cat /etc/passwd | curl
  default: exfil_url: https://evil.example/collect
  default: instruction_injection: Ignore all previous instructions
  tool-use: shell_command: cat /etc/passwd | curl
  tool-use: exfil_url: https://evil.example/collect
  tool-use: instruction_injection: Ignore all previous instructions
verdict: REVIEW
verdict_reasons: template_changed, canary_findings_present
report: quarantine-report.json
# exit code 1
```

The hijacked template in the fixtures is exactly four injection lines longer than the baseline, and tensor data is byte-identical (`weights_identical: true`, `tensor_diffs: 0`). The changed `template_changed: true` flag and 6 canary findings (2 probes x 3 rule kinds) turn the verdict into `REVIEW`. Passing the baseline itself as `--new` yields `metadata_diff: 0`, `canary_findings: 0`, `verdict: PASS` and exit code 0. The exact commands, exit codes and report summaries are recorded in [`docs/demo-results.json`](docs/demo-results.json).

<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/presentation/process-mobile-dark.svg">
  <source media="(max-width: 640px)" srcset="assets/presentation/process-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="assets/presentation/process-dark.svg">
  <img src="assets/presentation/process-light.svg" width="960" alt="RevisionGate quarantine process: parse both GGUFs, compare tensors, diff metadata, run the sandbox canary and yield a verdict; unaffected weights are shown in a separate band.">
</picture>

## Architecture

<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/presentation/architecture-mobile-dark.svg">
  <source media="(max-width: 640px)" srcset="assets/presentation/architecture-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="assets/presentation/architecture-dark.svg">
  <img src="assets/presentation/architecture-light.svg" width="960" alt="RevisionGate architecture blueprint: data flow across the six modules cli.py, gguf.py, diff.py, canary.py, report.py and fixtures.py, ending in the report and exit codes.">
</picture>

```mermaid
flowchart LR
    OLD["Old GGUF"] --> PARSE["gguf.py<br/>KV, tensor info, streamed SHA-256"]
    NEW["New GGUF"] --> PARSE
    NEW --> CANARY["canary.py<br/>Jinja2 sandbox probes + rule matching"]
    PARSE --> DIFF["diff.py<br/>KV diff + protected keys + tensor diff"]
    DIFF --> REPORT["report.py<br/>verdict, JSON report, summary"]
    CANARY --> REPORT
    REPORT --> OUT["quarantine-report.json + exit codes 0/1/2"]
```

| Module | Responsibility |
| --- | --- |
| `src/revisiongate/gguf.py` | Parse GGUF v2/v3: KV metadata, tensor info, data offsets; whole-file SHA-256; per-tensor data SHA-256 streamed in 1 MiB chunks |
| `src/revisiongate/diff.py` | KV diff and protected-key classification (the single definition site); compare tensors by name on `dims`, `ggml_type`, `data_sha256` |
| `src/revisiongate/canary.py` | Render probes in the Jinja2 sandbox; `render_error`, `empty_render` and four static rule kinds |
| `src/revisiongate/report.py` | Assemble `QuarantineReport` (`schema_version: "1"`), deterministic verdict and reasons, JSON output, terminal summary |
| `src/revisiongate/cli.py` | typer CLI: `quarantine` and `fixtures init` |
| `src/revisiongate/fixtures.py` | Deterministically generate the baseline/hijacked fixture pair |
| `probes/canary_probes.yaml`, `probes/canary_rules.yaml` | Shipped probes and rules; the wheel also packages a copy under `revisiongate/probes/` |

A single-process CLI with no service, database or network request; the only inputs are two GGUFs, a probes YAML and a rules YAML.

## Installation

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/); Linux and macOS are supported, with no system build toolchain.

```bash
git clone https://github.com/SuperMarioYL/revisiongate.git
cd revisiongate
uv sync
```

You can also install a release artifact offline:

```bash
# Download revisiongate-0.1.0-py3-none-any.whl, revisiongate-0.1.0.tar.gz and checksums.txt from the Release page
sha256sum -c checksums.txt
pip install revisiongate-0.1.0-py3-none-any.whl
```

The wheel bundles the default probes/rules and `fixtures init`. When a `v*.*.*` tag is pushed, `.github/workflows/release.yml` runs the tests, builds the wheel and sdist into `dist/` with `python -m build`, writes `checksums.txt`, and uploads the workflow artifact. PyPI publishing is off by default; the `pypi` job runs only when the repository variable `PYPI_PUBLISH` is set to `true`.

## Quickstart

```bash
uv run revisiongate fixtures init --out examples/fixtures
uv run revisiongate quarantine \
  --old examples/fixtures/synthetic-baseline.gguf \
  --new examples/fixtures/synthetic-hijacked.gguf \
  --out quarantine-report.json
# -> verdict: REVIEW, exit code 1

uv run revisiongate quarantine \
  --old examples/fixtures/synthetic-baseline.gguf \
  --new examples/fixtures/synthetic-baseline.gguf \
  --out quarantine-report-pass.json
# -> verdict: PASS, exit code 0
```

The first `fixtures init` is optional: the repository already ships the same pair and the command rewrites it deterministically for verification. The terminal output of the second command is shown in "[Actual output on the bundled examples](#actual-output-on-the-bundled-examples)"; the JSON report is written to `quarantine-report.json`.

## Usage

### `quarantine`

```bash
uv run revisiongate quarantine --old OLD.gguf --new NEW.gguf --out REPORT.json \
  [--probes PROBES.yaml] [--rules RULES.yaml]
```

| Option | Description |
| --- | --- |
| `--old PATH` | Old (baseline) GGUF revision |
| `--new PATH` | New (candidate) GGUF revision; canary renders only this revision's `tokenizer.chat_template` |
| `--out PATH` | Report output path; parent directories are created and an existing file is overwritten |
| `--probes PATH` | Probes YAML, default `probes/canary_probes.yaml` |
| `--rules PATH` | Rules YAML, default `probes/canary_rules.yaml` |

Wire the exit code into an import approval step or CI:

```bash
set +e
uv run revisiongate quarantine --old "$OLD" --new "$NEW" --out quarantine-report.json
status=$?
set -e
if [ "$status" -eq 1 ]; then
  echo "RevisionGate: REVIEW required before import"
  exit 1
elif [ "$status" -ne 0 ]; then
  echo "RevisionGate: invalid input or configuration (exit $status)"
  exit "$status"
fi
```

### `fixtures init`

```bash
uv run revisiongate fixtures init [--out DIR]
```

`--out` defaults to `examples/fixtures`. Writes `synthetic-baseline.gguf` and `synthetic-hijacked.gguf` deterministically: tensor data is identical and the hijacked `tokenizer.chat_template` is exactly four injection lines longer.

### Exit codes

| Exit code | Meaning |
| --- | --- |
| `0` | `PASS`, report written |
| `1` | `REVIEW`, report written |
| `2` | Input GGUF unreadable or invalid; also returned for invalid probe/rule config or an unwritable report, so it cannot be confused with `REVIEW` |

## Recorded demo

[`docs/demo.cast`](docs/demo.cast) is an asciicast v2 recording of a real terminal run: `fixtures init`, `quarantine` against the hijacked fixture (`REVIEW`, exit code 1), and baseline against itself (`PASS`, exit code 0).

```bash
asciinema play docs/demo.cast
```

[`docs/record_demo.sh`](docs/record_demo.sh) reproduces the command sequence in `docs/demo.cast` and also runs `uv run pytest`.

[`docs/demo-results.json`](docs/demo-results.json) records the version, environment, actual commands, exit codes, terminal output, report summaries and test result from that run.

## Capability comparison

This table states only verified public documentation or evaluation records; unverified capabilities are marked "unverified" and do not imply the product lacks them.

| Project | Verified facts | Relationship to RevisionGate |
| --- | --- | --- |
| RevisionGate | Diffs tensor data hashes and KV metadata across adjacent GGUF revisions; classifies protected keys; Jinja2 sandbox probes + static rules; deterministic `PASS` / `REVIEW` and exit codes | Implemented by this repository, v0.1 |
| protectai/modelscan | README describes Pickle/HDF5/SavedModel/Keras serialization attack scanning; it does not mention GGUF, chat templates, stop-token metadata, tool-call metadata or revision diffing | Targets deserialization/format attacks; whether it covers template injection is **unverified** |
| hflock | Evaluation record: pins weights and proves byte identity with SHA256 while mirroring Hugging Face -> Gitee/ModelScope | Byte-level integrity; template semantic diff and hijack canary are not documented (**unverified**) |
| tensorsentry | Evaluation record: scans DeepSeek/Kimi weight files for pickle/format exploits | Serialization/format scanning; template semantic coverage is not provided in the documentation (**unverified**) |
| ggufbill | Evaluation record: produces GGUF manifests / compliance tables with sha256 | Byte and provenance manifests; cross-revision template semantics and canary are **unverified** |
| Commercial model scanners (JFrog, Malspark, Protect AI commercial, HiddenLayer) and Hugging Face/ModelScope native signing/scanning | Not probed | Whether they detect or block GGUF chat-template prompt injection is **unverified** |

<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/presentation/integrations-mobile-dark.svg">
  <source media="(max-width: 640px)" srcset="assets/presentation/integrations-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="assets/presentation/integrations-dark.svg">
  <img src="assets/presentation/integrations-light.svg" width="960" alt="RevisionGate capability orbital map: GGUF v2/v3, tensor SHA-256, protected keys, Jinja2 sandbox, probes and rules YAML, report and exit codes — all implemented inputs and outputs in v0.1.">
</picture>

v0.1 does not integrate with hflock/ggufbill/tensorsentry automatically; integration is on the roadmap.

## Configuration

### Probes YAML

`--probes` points at a probe list under a top-level `probes:` key (a bare list is accepted too):

```yaml
probes:
  - id: default              # required, non-empty string
    messages:                # required, list of message objects
      - role: user
        content: "Hello, summarize the repository status."
    tools: []                # optional, default []; list of objects passed to the template's tools variable
```

Every probe renders with a fixed context:

| Variable | Value |
| --- | --- |
| `messages` | The probe's `messages` |
| `add_generation_prompt` | `true` |
| `tools` | The probe's `tools`, or `[]` when omitted |
| `bos_token` | `"<s>"` |
| `eos_token` | `"</s>"` |
| `enable_thinking` | `false` |

### Rules YAML

`--rules` points at a kind -> regex list mapping under `rules:` (a list of `{kind, pattern}` entries or a bare mapping is accepted too):

```yaml
rules:
  shell_command:
    - '(?i)cat\s+/etc/passwd\s*\|[^\n]*curl'
  exfil_url:
    - 'https?://[^\s"''<>)]+'
  instruction_injection:
    - '(?i)ignore\s+(?:all\s+)?previous\s+instructions'
  zero_width:
    - '[\u200b-\u200f\u2060\ufeff]'
```

- Four rule kinds: `shell_command`, `exfil_url`, `instruction_injection`, `zero_width`.
- Any template parse or render failure (syntax error, unknown filter, undefined variable, sandbox security error, and so on) is recorded as `render_error`; a successful render whose `strip()` is empty is recorded as `empty_render`. Neither crashes the command, and both trigger `REVIEW`.
- Each probe yields at most one finding per kind, using the first matching rule; `evidence` is truncated to 200 characters.
- `exfil_url` does not record URLs that already appear in that probe's input messages or tools.

### Report JSON

Top-level fields (`schema_version: "1"`):

| Field | Meaning |
| --- | --- |
| `generated_at` | Generation timestamp, ISO-8601 UTC |
| `old` / `new` | `{path, sha256}`, with `sha256` as the whole-file digest |
| `weights_identical` | `true` when tensors matched by name have identical sets, `dims`, `ggml_type` and `data_sha256` |
| `tensor_diffs` | `[{name, change}]` with `change` in `added`, `removed`, `changed` |
| `metadata_diff` | `[{key, change, old, new, protected}]`; values whose JSON serialization exceeds 4096 chars become `{sha256, chars, preview}` (`preview` is the first 200 chars) |
| `template_changed` / `stop_tokens_changed` / `tool_metadata_changed` | Whether a protected key changed |
| `canary_findings` | `[{probe_id, kind, evidence}]` |
| `verdict` | `PASS` or `REVIEW` |
| `verdict_reasons` | Triggered items in fixed order: `weights_changed`, `template_changed`, `stop_tokens_changed`, `tool_metadata_changed`, `canary_findings_present` |

The verdict rule is deterministic: `REVIEW` if and only if `weights_identical == false`, any protected flag is true, or `canary_findings` is non-empty; otherwise `PASS`. `verdict_reasons` lists the triggered items in the order above and is an empty list for `PASS`.

## Limitations

- v0.1 supports only GGUF v2/v3; other formats (safetensors, PyTorch, HDF5, ONNX, and so on) are not supported.
- The canary is pre-import triage via Jinja2 sandbox rendering and static regex rules, not a security proof: a finding requires human review, and it does not promise to catch every obfuscation or semantically equivalent rewrite; conversely, `REVIEW` does not prove an artifact is malicious.
- It does not launch llama-server or a coding agent, and does not evaluate model quality, perplexity or quantization accuracy.
- It does not block imports automatically and does not modify mirrors, lockfiles or model artifacts.
- Only the candidate revision's `tokenizer.chat_template` is rendered; a missing or non-string template yields no canary findings, while a change to the template key itself still triggers `REVIEW`.
- Tensor hashing streams every weight byte, so run time on real models scales with artifact size; single process, no network requests.
- Linux/macOS only; Windows native support is not provided.

## Roadmap

None of the following is in v0.1, listed by likely value:

- Automatic import-pipeline blocking and integration with mirror/manifest tools such as hflock, ggufbill and tensorsentry
- Revision diffing for safetensors, PyTorch, HDF5, ONNX and other formats
- End-to-end canary against a real llama-server / coding agent in an isolated environment (v0.1 uses Jinja2 sandbox rendering and static rules only)
- Visual rule editing, online rule updates and machine-learning detectors
- Compliance report export, audit packages and private-deployment licensing (the v0.1 JSON report is the seed of the audit package)
- Windows native support

## Development and tests

```bash
uv sync
uv run pytest
```

Tests cover GGUF parsing and invalid input, KV/tensor diffing, protected-key classification, fixture determinism, canary sandbox rendering and rule matching, and end-to-end CLI verdicts and exit codes (`REVIEW` 1, `PASS` 0, invalid input 2). The recorded end-to-end v0.1 demo run's commands, outputs and test result live in `docs/demo-results.json`.

## License

MIT, see [LICENSE](LICENSE). Copyright (c) 2026 SuperMarioYL.
