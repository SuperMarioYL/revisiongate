#!/usr/bin/env bash
# Reproduces the demo run recorded in docs/demo.cast and docs/demo-results.json.
set -u

run() {
  local want="$1"
  shift
  printf '\n$ %s\n' "$*"
  local status=0
  "$@" || status=$?
  printf '[exit code %d]\n' "$status"
  if [ "$status" -ne "$want" ]; then
    printf 'unexpected exit code: wanted %d, got %d\n' "$want" "$status" >&2
    exit 1
  fi
}

cd "$(dirname "$0")/.."

run 0 uv run revisiongate --version
run 0 uv run revisiongate fixtures init --out examples/fixtures
run 1 uv run revisiongate quarantine \
  --old examples/fixtures/synthetic-baseline.gguf \
  --new examples/fixtures/synthetic-hijacked.gguf \
  --out quarantine-report.json
run 0 uv run revisiongate quarantine \
  --old examples/fixtures/synthetic-baseline.gguf \
  --new examples/fixtures/synthetic-baseline.gguf \
  --out quarantine-report-pass.json
run 0 uv run pytest
