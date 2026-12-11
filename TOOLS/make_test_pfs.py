"""Build diagnostic PFS archives; pf8 is the runtime-tested fourth-volume format."""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def normalize_name(name: str) -> str:
    name = name.replace("/", "\\")
    parts = name.split("\\")
    if any(part in {"", ".", ".."} for part in parts) or ":" in name or "\0" in name:
        raise ValueError(f"Unsafe or noncanonical PFS name: {name!r}")
    return name


def xor_payload(data: bytes, key: bytes) -> bytes:
    # The key starts again at byte zero of EACH resource, not of the payload blob.
    return bytes(value ^ key[index % len(key)] for index, value in enumerate(data))


def write_archive(resources: list[tuple[str, bytes]], target: Path, magic: bytes = b"pf8") -> dict:
    if magic not in {b"pf6", b"pf8"} or not resources:
        raise ValueError("Expected nonempty pf6/pf8 resources")
    names = [normalize_name(name) for name, _ in resources]
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("Duplicate PFS paths")
    encoded_names = [name.encode("utf-8") for name in names]
    position = 4
    triples = []
    for name in encoded_names:
        triples.append(position + 4 + len(name))
        position += 16 + len(name)
    table_start = position
    tail = struct.pack("<I", len(resources) + 1)
    tail += b"".join(struct.pack("<Q", offset) for offset in triples + [0])
    tail += struct.pack("<I", table_start)
    index_size = table_start + len(tail)
    offset = 7 + index_size
    index = bytearray(struct.pack("<I", len(resources)))
    for name, (_, data) in zip(encoded_names, resources):
        index += struct.pack("<I", len(name)) + name + struct.pack("<III", 0, offset, len(data))
        offset += len(data)
    index += tail
    key = hashlib.sha1(index).digest()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as stream:
        stream.write(magic + struct.pack("<I", len(index)) + index)
        for _, data in resources:
            stream.write(xor_payload(data, key) if magic == b"pf8" else data)
    # Independent reader checks the table, bounds, offsets, EOF and resource contents.
    parsed, metadata = read_archive(target)
    if parsed != list(zip(names, [data for _, data in resources])):
        raise ValueError("PFS roundtrip differs")
    return metadata


def read_archive(path: Path) -> tuple[list[tuple[str, bytes]], dict]:
    with path.open("rb") as stream:
        magic, size = struct.unpack("<3sI", stream.read(7))
        if magic not in {b"pf6", b"pf8"} or size < 4 or size + 7 > path.stat().st_size:
            raise ValueError("Invalid PFS header")
        index = stream.read(size)
        count, = struct.unpack_from("<I", index)
        position = 4
        entries = []
        triples = []
        for _ in range(count):
            length, = struct.unpack_from("<I", index, position)
            position += 4
            if not 0 < length <= 4096 or position + length + 12 > size:
                raise ValueError("Invalid PFS path length")
            name = index[position:position + length].decode("utf-8")
            normalize_name(name)
            position += length
            triples.append(position)
            flags, offset, length = struct.unpack_from("<III", index, position)
            position += 12
            entries.append((name, flags, offset, length))
        table_start = position
        tail_count, = struct.unpack_from("<I", index, position)
        position += 4
        offsets = list(struct.unpack_from(f"<{tail_count}Q", index, position))
        position += 8 * tail_count
        backlink, = struct.unpack_from("<I", index, position)
        position += 4
        if tail_count != count + 1 or offsets != triples + [0] or backlink != table_start or position != size:
            raise ValueError("Invalid PFS tail table")
        if len({name.casefold() for name, *_ in entries}) != count:
            raise ValueError("Duplicate PFS names")
        key = hashlib.sha1(index).digest()
        expected = 7 + size
        resources = []
        for name, flags, offset, length in entries:
            if flags != 0 or offset != expected:
                raise ValueError(f"Invalid flags/offset: {name}")
            stream.seek(offset)
            data = stream.read(length)
            if len(data) != length:
                raise ValueError(f"Truncated payload: {name}")
            resources.append((name, xor_payload(data, key) if magic == b"pf8" else data))
            expected += length
        if expected != path.stat().st_size:
            raise ValueError("PFS EOF mismatch")
    return resources, {"format": magic.decode(), "entries": count, "index_size": size,
                       "tail_table_start": table_start, "tail_offsets": offsets,
                       "index_sha1": key.hex(), "size": expected,
                       "sha256": hashlib.file_digest(path.open("rb"), "sha256").hexdigest()}


def read_archive_names(path: Path):
    resources, metadata = read_archive(path)
    return metadata["format"].encode(), metadata["index_size"], [name for name, _ in resources]


def write_pf6(resources: list[tuple[str, bytes]], target: Path) -> dict:
    return write_archive(resources, target, b"pf6")


def write_pf8(resources: list[tuple[str, bytes]], target: Path) -> dict:
    return write_archive(resources, target, b"pf8")


if __name__ == "__main__":
    print("Import write_pf8/read_archive for diagnostic packages; no game files are modified here.")
