"""Minimal GGUF v2/v3 reader for RevisionGate.

Only the slices RevisionGate needs are implemented: the KV metadata table,
tensor info table, data-section offsets, whole-file SHA-256 and per-tensor
data SHA-256 streamed in 1 MiB chunks.
"""
from __future__ import annotations

import hashlib
import math
import os
import struct
from dataclasses import dataclass
from typing import Any, BinaryIO

GGUF_MAGIC = b"GGUF"
GGUF_VERSIONS = (2, 3)
DEFAULT_ALIGNMENT = 32
HASH_CHUNK_SIZE = 1024 * 1024

# ggml_type -> (elements per block, bytes per block)
_GGML_TYPE_LAYOUT: dict[int, tuple[int, int]] = {
    0: (1, 4),     # F32
    1: (1, 2),     # F16
    2: (32, 18),   # Q4_0
    3: (32, 20),   # Q4_1
    6: (32, 22),   # Q5_0
    7: (32, 24),   # Q5_1
    8: (32, 34),   # Q8_0
    9: (32, 36),   # Q8_1
    10: (256, 84),  # Q2_K
    11: (256, 110),  # Q3_K
    12: (256, 144),  # Q4_K
    13: (256, 176),  # Q5_K
    14: (256, 210),  # Q6_K
    15: (256, 292),  # Q8_K
    16: (256, 66),  # IQ2_XXS
    17: (256, 74),  # IQ2_XS
    18: (256, 98),  # IQ3_XXS
    19: (256, 50),  # IQ1_S
    20: (32, 18),  # IQ4_NL
    21: (256, 110),  # IQ3_S
    22: (256, 82),  # IQ2_S
    23: (256, 136),  # IQ4_XS
    24: (1, 1),    # I8
    25: (1, 2),    # I16
    26: (1, 4),    # I32
    27: (1, 8),    # I64
    28: (1, 8),    # F64
    29: (256, 56),  # IQ1_M
    30: (1, 2),    # BF16
}

_SCALAR_READERS = {
    0: lambda r: r.unpack("<B"),
    1: lambda r: r.unpack("<b"),
    2: lambda r: r.unpack("<H"),
    3: lambda r: r.unpack("<h"),
    4: lambda r: r.unpack("<I"),
    5: lambda r: r.unpack("<i"),
    6: lambda r: r.unpack("<f"),
    7: lambda r: bool(r.unpack("<b")),
    10: lambda r: r.unpack("<Q"),
    11: lambda r: r.unpack("<q"),
    12: lambda r: r.unpack("<d"),
}


class GGUFError(Exception):
    """Raised when a file is unreadable or not a valid GGUF v2/v3 artifact."""


@dataclass(frozen=True)
class Tensor:
    name: str
    dims: tuple[int, ...]
    ggml_type: int
    data_sha256: str


@dataclass(frozen=True)
class GGUFRef:
    path: str
    sha256: str
    kv: dict[str, Any]
    tensors: tuple[Tensor, ...]


class _Reader:
    def __init__(self, fh: BinaryIO, path: str, size: int) -> None:
        self._fh = fh
        self.path = path
        self._size = size
        self._pos = 0

    @property
    def pos(self) -> int:
        return self._pos

    @property
    def remaining(self) -> int:
        return self._size - self._pos

    def read_exact(self, size: int) -> bytes:
        if size < 0 or size > self.remaining:
            raise GGUFError(f"{self.path}: unexpected end of file")
        data = self._fh.read(size)
        if len(data) != size:
            raise GGUFError(f"{self.path}: unexpected end of file")
        self._pos += size
        return data

    def unpack(self, fmt: str) -> Any:
        return struct.unpack(fmt, self.read_exact(struct.calcsize(fmt)))[0]

    def u32(self) -> int:
        return int(self.unpack("<I"))

    def u64(self) -> int:
        return int(self.unpack("<Q"))

    def string(self) -> str:
        length = self.u64()
        raw = self.read_exact(length)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise GGUFError(f"{self.path}: metadata string is not valid UTF-8") from exc


def _read_value(reader: _Reader, value_type: int) -> Any:
    if value_type == 8:
        return reader.string()
    if value_type == 9:
        element_type = reader.u32()
        count = reader.u64()
        # Every element consumes at least one byte, so a count past the
        # remaining file size can only be corruption.
        if count > reader.remaining:
            raise GGUFError(
                f"{reader.path}: array length {count} exceeds remaining file size"
            )
        return [_read_value(reader, element_type) for _ in range(count)]
    decode = _SCALAR_READERS.get(value_type)
    if decode is None:
        raise GGUFError(f"{reader.path}: unknown GGUF metadata value type {value_type}")
    return decode(reader)


def _hash_stream(fh: BinaryIO, start: int, length: int) -> str:
    digest = hashlib.sha256()
    fh.seek(start)
    remaining = length
    while remaining:
        chunk = fh.read(min(HASH_CHUNK_SIZE, remaining))
        if not chunk:
            raise GGUFError(f"file ended unexpectedly while hashing bytes at offset {start}")
        digest.update(chunk)
        remaining -= len(chunk)
    return digest.hexdigest()


def load_gguf(path: str | os.PathLike[str]) -> GGUFRef:
    """Parse a GGUF v2/v3 file and hash its content.

    Raises GGUFError for unreadable files, malformed headers, unsupported
    versions/value types, duplicate metadata keys or tensor data ranges that
    fall outside the file.
    """
    source = os.fspath(path)
    try:
        fh = open(source, "rb")
    except OSError as exc:
        raise GGUFError(f"{source}: cannot open file: {exc}") from exc

    with fh:
        size = os.fstat(fh.fileno()).st_size
        reader = _Reader(fh, source, size)
        if size < 4:
            raise GGUFError(f"{source}: not a GGUF file (file too small)")
        if reader.read_exact(4) != GGUF_MAGIC:
            raise GGUFError(f"{source}: not a GGUF file (bad magic)")

        version = reader.u32()
        if version not in GGUF_VERSIONS:
            raise GGUFError(f"{source}: unsupported GGUF version {version}")

        tensor_count = reader.u64()
        kv_count = reader.u64()
        if kv_count > size // 12:
            raise GGUFError(f"{source}: implausible metadata entry count {kv_count}")
        if tensor_count > size // 24:
            raise GGUFError(f"{source}: implausible tensor entry count {tensor_count}")

        kv: dict[str, Any] = {}
        for _ in range(kv_count):
            key = reader.string()
            if key in kv:
                # Duplicate keys are ambiguous between readers; reject them
                # instead of letting one definition shadow another.
                raise GGUFError(f"{source}: duplicate metadata key {key!r}")
            value_type = reader.u32()
            kv[key] = _read_value(reader, value_type)

        spans: list[tuple[str, tuple[int, ...], int, int, int]] = []
        names: set[str] = set()
        for _ in range(tensor_count):
            name = reader.string()
            if name in names:
                raise GGUFError(f"{source}: duplicate tensor name {name!r}")
            names.add(name)

            n_dims = reader.u32()
            if n_dims > 8:
                raise GGUFError(f"{source}: tensor {name!r} has too many dimensions ({n_dims})")
            dims = tuple(reader.u64() for _ in range(n_dims))
            ggml_type = reader.u32()
            offset = reader.u64()

            layout = _GGML_TYPE_LAYOUT.get(ggml_type)
            if layout is None:
                raise GGUFError(
                    f"{source}: tensor {name!r} uses unsupported ggml_type {ggml_type}"
                )
            block_elements, block_bytes = layout
            elements = math.prod(dims) if dims else 1
            if elements % block_elements != 0:
                raise GGUFError(
                    f"{source}: tensor {name!r} element count {elements} is not a multiple "
                    f"of ggml_type {ggml_type} block size {block_elements}"
                )
            nbytes = (elements // block_elements) * block_bytes
            spans.append((name, dims, ggml_type, offset, nbytes))

        alignment = kv.get("general.alignment", DEFAULT_ALIGNMENT)
        if isinstance(alignment, bool) or not isinstance(alignment, int) or alignment <= 0:
            raise GGUFError(f"{source}: invalid general.alignment {alignment!r}")

        data_start = (reader.pos + alignment - 1) // alignment * alignment
        if data_start > size:
            raise GGUFError(f"{source}: tensor data section starts past end of file")

        for name, _dims, _ggml_type, offset, nbytes in spans:
            if offset + nbytes > size - data_start:
                raise GGUFError(f"{source}: tensor {name!r} data range exceeds file size")

        file_sha256 = _hash_stream(fh, 0, size)
        tensors: list[Tensor] = []
        for name, dims, ggml_type, offset, nbytes in spans:
            tensors.append(
                Tensor(
                    name=name,
                    dims=dims,
                    ggml_type=ggml_type,
                    data_sha256=_hash_stream(fh, data_start + offset, nbytes),
                )
            )

    return GGUFRef(path=source, sha256=file_sha256, kv=kv, tensors=tuple(tensors))
