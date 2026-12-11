"""Read pf8/pf6 archive indexes and derive payload keys.

Header: 3-byte signature, uint32 index_size, uint32 entry_count.
The hashed index starts at offset 7 and includes entry_count. Each entry contains
uint32 path_length, path bytes, uint32 flags, uint32 payload_offset and uint32
payload_size. Offsets are validated against the containing archive.
"""
from __future__ import annotations

import hashlib
import json
import struct
from collections import Counter
from pathlib import Path

ROOT = Path(r"D:\SteamLibrary\steamapps\common\Sakura no Uta -To Dance Over the Cherry Blossoms- Demo")
OUT = Path(__file__).resolve().parents[1] / "REPORTS"


def read_archive(path: Path) -> tuple[list[dict], bytes, bytes]:
    file_size = path.stat().st_size
    entries = []
    with path.open("rb") as f:
        header = f.read(11)
        if len(header) != 11:
            raise ValueError(f"Truncated header in {path}")
        magic, index_size, entry_count = struct.unpack("<3sII", header)
        if magic not in (b"pf8", b"pf6"):
            raise ValueError(f"Unexpected magic in {path}: {magic!r}")
        if index_size < 4 or 7 + index_size > file_size:
            raise ValueError(f"Invalid index size {index_size} in {path}")
        f.seek(7)
        index_data = f.read(index_size)
        if len(index_data) != index_size:
            raise ValueError(f"Truncated index in {path}")
        if struct.unpack_from("<I", index_data, 0)[0] != entry_count:
            raise ValueError(f"Entry count mismatch in index header: {path}")
        pos = 4
        for _ in range(entry_count):
            if pos + 4 > len(index_data):
                raise ValueError(f"Truncated entry length at {pos} in {path}")
            name_length = struct.unpack_from("<I", index_data, pos)[0]
            pos += 4
            if not 0 < name_length <= 4096 or pos + name_length + 12 > len(index_data):
                raise ValueError(f"Invalid name length {name_length} at {pos - 4} in {path}")
            name_bytes = index_data[pos:pos + name_length]
            pos += name_length
            unknown, offset, size = struct.unpack_from("<III", index_data, pos)
            pos += 12
            name = name_bytes.decode("utf-8", errors="backslashreplace")
            if offset + size > file_size:
                raise ValueError(f"Payload outside archive for {name}: {offset}+{size}>{file_size}")
            entries.append({"name": name, "offset": offset, "size": size, "unknown": unknown})
    return entries, index_data, magic


def read_index(path: Path) -> list[dict]:
    entries, _, _ = read_archive(path)
    return entries


def read_decryption_key(path: Path) -> bytes | None:
    _, index_data, magic = read_archive(path)
    if magic not in (b"pf4", b"pf5", b"pf8", b"pf9"):
        return None
    return hashlib.sha1(index_data).digest()


def main() -> None:
    all_entries = []
    summary = []
    for path in sorted(ROOT.glob("*.pfs*")):
        entries = read_index(path)
        for entry in entries:
            entry["archive"] = path.name
        all_entries.extend(entries)
        extensions = Counter(Path(e["name"]).suffix.lower() for e in entries)
        summary.append({"archive": path.name, "entries": len(entries), "extensions": dict(extensions)})
        print(path.name, len(entries), dict(extensions))
    (OUT / "pfs_index.json").write_text(json.dumps(all_entries, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "pfs_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    likely_text = [e for e in all_entries if any(part in e["name"].lower().split("\\") for part in ("script", "scripts", "text", "translation", "language", "conf", "config", "pc"))]
    (OUT / "pfs_text_candidates.json").write_text(json.dumps(likely_text, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Total entries: {len(all_entries)}; text/config candidates: {len(likely_text)}")


if __name__ == "__main__":
    main()
