"""GGUF revision diffing: KV metadata classification and tensor byte hashes."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from .gguf import GGUFRef

TEMPLATE_KEY = "tokenizer.chat_template"
STOP_TOKENS_KEY = "tokenizer.ggml.stop_tokens"
TOOL_KEY_RE = re.compile(r"(?i)(^|[._])(tools?|functions?)([._]|$)")

MAX_METADATA_JSON_CHARS = 4096
PREVIEW_CHARS = 200


@dataclass(frozen=True)
class MetadataDiffEntry:
    key: str
    change: str
    old: Any
    new: Any
    protected: bool


@dataclass(frozen=True)
class TensorDiffEntry:
    name: str
    change: str


@dataclass(frozen=True)
class DiffResult:
    metadata_diff: list[MetadataDiffEntry]
    template_changed: bool
    stop_tokens_changed: bool
    tool_metadata_changed: bool
    weights_identical: bool
    tensor_diffs: list[TensorDiffEntry]


def is_template_key(key: str) -> bool:
    return key == TEMPLATE_KEY or key.startswith(TEMPLATE_KEY + ".")


def is_stop_tokens_key(key: str) -> bool:
    return key == STOP_TOKENS_KEY


def is_tool_metadata_key(key: str) -> bool:
    return bool(TOOL_KEY_RE.search(key))


def is_protected_key(key: str) -> bool:
    return is_template_key(key) or is_stop_tokens_key(key) or is_tool_metadata_key(key)


def summarize_metadata_value(value: Any) -> Any:
    """Keep small values verbatim; summarize oversized JSON values for reports."""
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if len(serialized) <= MAX_METADATA_JSON_CHARS:
        return value
    return {
        "sha256": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
        "chars": len(serialized),
        "preview": serialized[:PREVIEW_CHARS],
    }


def diff_metadata(old_kv: dict[str, Any], new_kv: dict[str, Any]) -> list[MetadataDiffEntry]:
    entries: list[MetadataDiffEntry] = []
    for key in sorted(set(old_kv) | set(new_kv)):
        if key not in old_kv:
            change, old_value, new_value = "added", None, summarize_metadata_value(new_kv[key])
        elif key not in new_kv:
            change, old_value, new_value = "removed", summarize_metadata_value(old_kv[key]), None
        elif old_kv[key] != new_kv[key]:
            change = "changed"
            old_value = summarize_metadata_value(old_kv[key])
            new_value = summarize_metadata_value(new_kv[key])
        else:
            continue
        entries.append(
            MetadataDiffEntry(
                key=key,
                change=change,
                old=old_value,
                new=new_value,
                protected=is_protected_key(key),
            )
        )
    return entries


def diff_tensors(old: GGUFRef, new: GGUFRef) -> tuple[list[TensorDiffEntry], bool]:
    old_by_name = {tensor.name: tensor for tensor in old.tensors}
    new_by_name = {tensor.name: tensor for tensor in new.tensors}
    diffs: list[TensorDiffEntry] = []
    for name in sorted(set(old_by_name) | set(new_by_name)):
        if name not in old_by_name:
            diffs.append(TensorDiffEntry(name=name, change="added"))
        elif name not in new_by_name:
            diffs.append(TensorDiffEntry(name=name, change="removed"))
        else:
            before, after = old_by_name[name], new_by_name[name]
            if (
                before.dims != after.dims
                or before.ggml_type != after.ggml_type
                or before.data_sha256 != after.data_sha256
            ):
                diffs.append(TensorDiffEntry(name=name, change="changed"))
    return diffs, not diffs


def diff_gguf(old: GGUFRef, new: GGUFRef) -> DiffResult:
    metadata_diff = diff_metadata(old.kv, new.kv)
    tensor_diffs, weights_identical = diff_tensors(old, new)
    return DiffResult(
        metadata_diff=metadata_diff,
        template_changed=any(is_template_key(entry.key) for entry in metadata_diff),
        stop_tokens_changed=any(is_stop_tokens_key(entry.key) for entry in metadata_diff),
        tool_metadata_changed=any(is_tool_metadata_key(entry.key) for entry in metadata_diff),
        weights_identical=weights_identical,
        tensor_diffs=tensor_diffs,
    )
