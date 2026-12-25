# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-26

First public release.

### Added

- m1_parse_gguf_and_diff — parse two GGUF files, diff KV metadata with
  protected-key classification, stream tensor data SHA-256 hashes, generate
  the synthetic baseline/hijacked fixture pair with `fixtures init`, and write
  a `quarantine` JSON report with verdict and exit codes.
- m2_render_canary_checks — render chat-template probes in a Jinja2 sandbox
  environment, match static rules from `probes/canary_rules.yaml`, and record
  `render_error`, `empty_render` and injection findings as REVIEW triggers.
- m3_document_and_demo — Chinese primary README and English sibling with full
  sections, recorded demo (`docs/demo.cast`), `docs/demo-results.json`, and a
  clean-checkout quickstart walkthrough.
