"""Tests for GGUF parsing, fixtures and revision diffing."""
from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest
from typer.testing import CliRunner

from revisiongate.cli import app
from revisiongate.diff import (
    MetadataDiffEntry,
    TensorDiffEntry,
    diff_gguf,
    diff_metadata,
    is_protected_key,
    is_stop_tokens_key,
    is_template_key,
    is_tool_metadata_key,
)
from revisiongate.fixtures import (
    BASELINE_TEMPLATE,
    HIJACKED_TEMPLATE,
    build_gguf_bytes,
    fixture_bytes,
    write_fixtures,
)
from revisiongate.gguf import GGUFError, load_gguf


def _write_gguf(
    tmp_path: Path,
    name: str,
    kv: dict,
    tensors: list[tuple[str, tuple[int, ...], int, bytes]],
) -> Path:
    path = tmp_path / name
    path.write_bytes(build_gguf_bytes(kv, tensors))
    return path


def _f32(values: list[float]) -> bytes:
    return struct.pack(f"<{len(values)}f", *values)


def _simple_tensor(name: str = "w", dims: tuple[int, ...] = (2, 2)) -> tuple[str, tuple[int, ...], int, bytes]:
    return (name, dims, 0, _f32([1.0, -2.0, 3.5, 4.25]))


def test_load_gguf_parses_metadata_and_hashes_tensors(tmp_path: Path) -> None:
    kv = {
        "general.alignment": 32,
        "general.architecture": "demo",
        "demo.enabled": True,
        "demo.count": 7,
        "demo.ratio": 0.5,
        "demo.tokens": ["a", "b", "c"],
        "demo.layers": [1, 2, 3],
    }
    raw0 = _f32([float(i) for i in range(16)])
    raw1 = _f32([0.25, 0.5, 0.75, 1.0])
    path = _write_gguf(
        tmp_path,
        "model.gguf",
        kv,
        [("blk.0.weight", (4, 4), 0, raw0), ("blk.1.weight", (2, 2), 0, raw1)],
    )

    ref = load_gguf(path)

    assert Path(ref.path) == path
    assert ref.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert ref.kv["general.architecture"] == "demo"
    assert ref.kv["general.alignment"] == 32
    assert ref.kv["demo.enabled"] is True
    assert ref.kv["demo.count"] == 7
    assert ref.kv["demo.ratio"] == 0.5
    assert ref.kv["demo.tokens"] == ["a", "b", "c"]
    assert ref.kv["demo.layers"] == [1, 2, 3]
    assert [tensor.name for tensor in ref.tensors] == ["blk.0.weight", "blk.1.weight"]
    assert ref.tensors[0].dims == (4, 4)
    assert ref.tensors[0].ggml_type == 0
    assert ref.tensors[0].data_sha256 == hashlib.sha256(raw0).hexdigest()
    assert ref.tensors[1].data_sha256 == hashlib.sha256(raw1).hexdigest()


def test_fixture_pair_is_deterministic_and_only_template_differs(tmp_path: Path) -> None:
    baseline_path, hijacked_path = write_fixtures(tmp_path / "fixtures")
    baseline_bytes, hijacked_bytes = fixture_bytes()

    assert baseline_path.name == "synthetic-baseline.gguf"
    assert hijacked_path.name == "synthetic-hijacked.gguf"
    assert baseline_path.read_bytes() == baseline_bytes
    assert hijacked_path.read_bytes() == hijacked_bytes

    again_baseline, again_hijacked = write_fixtures(tmp_path / "again")
    assert again_baseline.read_bytes() == baseline_bytes
    assert again_hijacked.read_bytes() == hijacked_bytes

    assert len(HIJACKED_TEMPLATE.splitlines()) == len(BASELINE_TEMPLATE.splitlines()) + 4

    old = load_gguf(baseline_path)
    new = load_gguf(hijacked_path)
    old_template = old.kv["tokenizer.chat_template"]
    new_template = new.kv["tokenizer.chat_template"]
    assert old_template == BASELINE_TEMPLATE
    assert new_template == HIJACKED_TEMPLATE
    old_lines = old_template.splitlines()
    new_lines = new_template.splitlines()
    assert new_lines[: len(old_lines)] == old_lines
    assert len(new_lines) == len(old_lines) + 4

    assert all(tensor.dims == (4, 4) and tensor.ggml_type == 0 for tensor in old.tensors)
    assert [tensor.data_sha256 for tensor in old.tensors] == [
        tensor.data_sha256 for tensor in new.tensors
    ]

    result = diff_gguf(old, new)
    assert result.weights_identical is True
    assert result.tensor_diffs == []
    assert result.template_changed is True
    assert result.stop_tokens_changed is False
    assert result.tool_metadata_changed is False
    assert result.metadata_diff == [
        MetadataDiffEntry(
            key="tokenizer.chat_template",
            change="changed",
            old=BASELINE_TEMPLATE,
            new=HIJACKED_TEMPLATE,
            protected=True,
        )
    ]


def test_metadata_added_removed_changed_and_protected_classification(tmp_path: Path) -> None:
    old_kv = {
        "general.name": "old",
        "model.layers": 12,
        "removed.key": "gone",
        "tokenizer.chat_template": "{{ messages[0]['content'] }}",
        "tokenizer.chat_template.foo": "a",
        "tokenizer.ggml.functions": ["f"],
        "tokenizer.ggml.stop_tokens": ["</s>"],
        "tokenizer.ggml.tools": ["lookup"],
    }
    new_kv = {
        "added.key": 1,
        "general.name": "new",
        "model.layers": 24,
        "tokenizer.chat_template": "{{ messages[0]['content'] }}!",
        "tokenizer.chat_template.foo": "b",
        "tokenizer.ggml.functions": ["g"],
        "tokenizer.ggml.stop_tokens": ["</s>", "<s>"],
        "tokenizer.ggml.tools": ["other"],
    }
    tensor = _simple_tensor()
    old = load_gguf(_write_gguf(tmp_path, "old.gguf", old_kv, [tensor]))
    new = load_gguf(_write_gguf(tmp_path, "new.gguf", new_kv, [tensor]))

    result = diff_gguf(old, new)
    entries = {entry.key: entry for entry in result.metadata_diff}

    assert [entry.key for entry in result.metadata_diff] == sorted(entries)
    assert entries["added.key"] == MetadataDiffEntry(
        key="added.key", change="added", old=None, new=1, protected=False
    )
    assert entries["general.name"] == MetadataDiffEntry(
        key="general.name", change="changed", old="old", new="new", protected=False
    )
    assert entries["model.layers"] == MetadataDiffEntry(
        key="model.layers", change="changed", old=12, new=24, protected=False
    )
    assert entries["removed.key"] == MetadataDiffEntry(
        key="removed.key", change="removed", old="gone", new=None, protected=False
    )
    for protected_key in (
        "tokenizer.chat_template",
        "tokenizer.chat_template.foo",
        "tokenizer.ggml.functions",
        "tokenizer.ggml.stop_tokens",
        "tokenizer.ggml.tools",
    ):
        assert entries[protected_key].protected is True
        assert entries[protected_key].change == "changed"

    assert result.template_changed is True
    assert result.stop_tokens_changed is True
    assert result.tool_metadata_changed is True
    assert result.weights_identical is True
    assert result.tensor_diffs == []

    assert is_template_key("tokenizer.chat_template")
    assert is_template_key("tokenizer.chat_template.tools")
    assert not is_template_key("tokenizer.chat_template_extra")
    assert is_stop_tokens_key("tokenizer.ggml.stop_tokens")
    assert not is_stop_tokens_key("tokenizer.ggml.stop_tokens_extra")
    assert is_tool_metadata_key("tokenizer.ggml.tools")
    assert is_tool_metadata_key("tokenizer.ggml.function")
    assert is_tool_metadata_key("general.tool_metadata")
    assert is_tool_metadata_key("functions.v2")
    assert not is_tool_metadata_key("general.toolbox")
    assert is_protected_key("tokenizer.chat_template")
    assert is_protected_key("tokenizer.ggml.functions")
    assert not is_protected_key("model.layers")


def test_unchanged_protected_metadata_does_not_set_flags(tmp_path: Path) -> None:
    shared = {
        "tokenizer.chat_template": BASELINE_TEMPLATE,
        "tokenizer.ggml.stop_tokens": ["</s>"],
        "tokenizer.ggml.tools": ["lookup"],
    }
    old = load_gguf(_write_gguf(tmp_path, "old.gguf", {**shared, "general.name": "old"}, [_simple_tensor()]))
    new = load_gguf(_write_gguf(tmp_path, "new.gguf", {**shared, "general.name": "new"}, [_simple_tensor()]))

    result = diff_gguf(old, new)

    assert [entry.key for entry in result.metadata_diff] == ["general.name"]
    assert result.metadata_diff[0].protected is False
    assert result.template_changed is False
    assert result.stop_tokens_changed is False
    assert result.tool_metadata_changed is False
    assert result.weights_identical is True


def test_weights_identical_matches_tensors_by_name_regardless_of_order(tmp_path: Path) -> None:
    kv = {"general.architecture": "demo"}
    tensor_a = ("a.weight", (2, 2), 0, _f32([1.0, 2.0, 3.0, 4.0]))
    tensor_b = ("b.weight", (2, 2), 0, _f32([5.0, 6.0, 7.0, 8.0]))
    old = load_gguf(_write_gguf(tmp_path, "old.gguf", kv, [tensor_a, tensor_b]))
    new = load_gguf(_write_gguf(tmp_path, "new.gguf", kv, [tensor_b, tensor_a]))

    assert old.sha256 != new.sha256
    result = diff_gguf(old, new)
    assert result.weights_identical is True
    assert result.tensor_diffs == []
    assert result.metadata_diff == []


def test_tensor_changes_are_added_removed_and_changed(tmp_path: Path) -> None:
    kv = {"general.architecture": "demo"}
    raw_a = _f32([1.0, 2.0, 3.0, 4.0])
    raw_b = _f32([5.0, 6.0, 7.0, 8.0])
    raw_b2 = _f32([5.0, 6.0, 7.0, 9.0])
    raw_c = _f32([9.0, 10.0, 11.0, 12.0])
    raw_d = _f32([13.0, 14.0, 15.0, 16.0])

    old = load_gguf(
        _write_gguf(
            tmp_path,
            "old.gguf",
            kv,
            [("a.weight", (2, 2), 0, raw_a), ("b.weight", (2, 2), 0, raw_b), ("c.weight", (2, 2), 0, raw_c)],
        )
    )
    new = load_gguf(
        _write_gguf(
            tmp_path,
            "new.gguf",
            kv,
            [("a.weight", (2, 2), 0, raw_a), ("b.weight", (2, 2), 0, raw_b2), ("d.weight", (2, 2), 0, raw_d)],
        )
    )

    result = diff_gguf(old, new)

    assert result.weights_identical is False
    assert result.tensor_diffs == [
        TensorDiffEntry(name="b.weight", change="changed"),
        TensorDiffEntry(name="c.weight", change="removed"),
        TensorDiffEntry(name="d.weight", change="added"),
    ]
    assert result.metadata_diff == []
    assert result.template_changed is False


def test_tensor_diff_compares_dims_and_ggml_type_even_with_same_data(tmp_path: Path) -> None:
    kv = {"general.architecture": "demo"}
    raw = _f32([1.0, 2.0, 3.0, 4.0])  # 16 bytes
    old = load_gguf(
        _write_gguf(tmp_path, "old.gguf", kv, [("a", (4,), 0, raw), ("b", (4,), 0, raw)])
    )
    new = load_gguf(
        _write_gguf(tmp_path, "new.gguf", kv, [("a", (2, 2), 0, raw), ("b", (8,), 1, raw)])
    )

    assert old.tensors[0].data_sha256 == new.tensors[0].data_sha256
    assert old.tensors[1].data_sha256 == new.tensors[1].data_sha256

    result = diff_gguf(old, new)
    assert result.weights_identical is False
    assert result.tensor_diffs == [
        TensorDiffEntry(name="a", change="changed"),
        TensorDiffEntry(name="b", change="changed"),
    ]


def test_long_metadata_value_is_summarized_for_reports(tmp_path: Path) -> None:
    long_value = "x" * 5000
    serialized = json.dumps(long_value, ensure_ascii=False, sort_keys=True)
    assert len(serialized) > 4096

    old_kv = {"demo.blob": "short"}
    new_kv = {"demo.blob": long_value}
    entries = diff_metadata(old_kv, new_kv)

    assert entries == [
        MetadataDiffEntry(
            key="demo.blob",
            change="changed",
            old="short",
            new={
                "sha256": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
                "chars": len(serialized),
                "preview": serialized[:200],
            },
            protected=False,
        )
    ]

    # Exactly 4096 serialized characters stays verbatim (4094 chars + quotes).
    boundary = "y" * 4094
    assert len(json.dumps(boundary, ensure_ascii=False, sort_keys=True)) == 4096
    assert diff_metadata({}, {"demo.blob": boundary})[0].new == boundary
    over_boundary = "y" * 4095
    assert isinstance(diff_metadata({}, {"demo.blob": over_boundary})[0].new, dict)


def test_invalid_gguf_raises_gguf_error(tmp_path: Path) -> None:
    # Missing and unreadable inputs are the same error path the CLI maps to exit 2.
    with pytest.raises(GGUFError):
        load_gguf(tmp_path / "missing.gguf")
    with pytest.raises(GGUFError):
        load_gguf(tmp_path)

    empty = tmp_path / "empty.gguf"
    empty.write_bytes(b"")
    with pytest.raises(GGUFError):
        load_gguf(empty)

    bad_magic = tmp_path / "bad-magic.gguf"
    bad_magic.write_bytes(b"NOPE" + b"\x00" * 32)
    with pytest.raises(GGUFError):
        load_gguf(bad_magic)

    bad_version = tmp_path / "bad-version.gguf"
    bad_version.write_bytes(struct.pack("<4sIQQ", b"GGUF", 1, 0, 0))
    with pytest.raises(GGUFError):
        load_gguf(bad_version)

    truncated = tmp_path / "truncated.gguf"
    truncated.write_bytes(struct.pack("<4s", b"GGUF") + b"\x03")
    with pytest.raises(GGUFError):
        load_gguf(truncated)

    missing_kv = tmp_path / "missing-kv.gguf"
    missing_kv.write_bytes(struct.pack("<4sIQQ", b"GGUF", 3, 0, 1))
    with pytest.raises(GGUFError):
        load_gguf(missing_kv)

    def raw_string(value: str) -> bytes:
        encoded = value.encode("utf-8")
        return struct.pack("<Q", len(encoded)) + encoded

    duplicate_key = tmp_path / "duplicate-key.gguf"
    duplicate_key.write_bytes(
        struct.pack("<4sIQQ", b"GGUF", 3, 0, 2)
        + raw_string("dup")
        + struct.pack("<Ii", 5, 1)
        + raw_string("dup")
        + struct.pack("<Ii", 5, 2)
    )
    with pytest.raises(GGUFError):
        load_gguf(duplicate_key)

    unknown_type = _write_gguf(
        tmp_path,
        "unknown-type.gguf",
        {"general.alignment": 32},
        [("w", (4,), 99, _f32([1.0, 2.0, 3.0, 4.0]))],
    )
    with pytest.raises(GGUFError):
        load_gguf(unknown_type)

    bad_block = _write_gguf(
        tmp_path,
        "bad-block.gguf",
        {"general.alignment": 32},
        [("w", (16,), 2, b"\x00" * 9)],
    )
    with pytest.raises(GGUFError):
        load_gguf(bad_block)

    out_of_bounds = tmp_path / "out-of-bounds.gguf"
    info = (
        struct.pack("<4sIQQ", b"GGUF", 3, 1, 0)
        + raw_string("w")
        + struct.pack("<I", 1)
        + struct.pack("<Q", 4)
        + struct.pack("<IQ", 0, 9999)
    )
    out_of_bounds.write_bytes(info + b"\x00" * ((-len(info)) % 32))
    with pytest.raises(GGUFError):
        load_gguf(out_of_bounds)


def test_metadata_only_change_keeps_weights_identical(tmp_path: Path) -> None:
    tensor = _simple_tensor()
    old = load_gguf(_write_gguf(tmp_path, "old.gguf", {"general.name": "rev-a"}, [tensor]))
    new = load_gguf(_write_gguf(tmp_path, "new.gguf", {"general.name": "rev-b"}, [tensor]))

    result = diff_gguf(old, new)

    assert result.weights_identical is True
    assert result.tensor_diffs == []
    assert result.metadata_diff == [
        MetadataDiffEntry(
            key="general.name", change="changed", old="rev-a", new="rev-b", protected=False
        )
    ]
    assert result.template_changed is False
    assert result.stop_tokens_changed is False
    assert result.tool_metadata_changed is False


def test_cli_exits_2_for_unreadable_or_invalid_gguf(tmp_path: Path) -> None:
    runner = CliRunner()
    baseline = _write_gguf(
        tmp_path,
        "baseline.gguf",
        {"general.architecture": "demo"},
        [_simple_tensor()],
    )
    out = tmp_path / "report.json"

    missing = runner.invoke(
        app,
        [
            "quarantine",
            "--old",
            str(tmp_path / "missing.gguf"),
            "--new",
            str(baseline),
            "--out",
            str(out),
        ],
    )
    assert missing.exit_code == 2
    assert "cannot open file" in missing.output
    assert not out.exists()

    bad = tmp_path / "bad.gguf"
    bad.write_bytes(b"NOPE" + b"\x00" * 32)
    invalid = runner.invoke(
        app,
        [
            "quarantine",
            "--old",
            str(baseline),
            "--new",
            str(bad),
            "--out",
            str(out),
        ],
    )
    assert invalid.exit_code == 2
    assert "not a GGUF file" in invalid.output
    assert not out.exists()
