"""Decode selected Artemis resources using the containing pf8 index key."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from list_pfs import read_decryption_key

BASE = Path(__file__).resolve().parents[1]
ROOT = Path(r"D:\SteamLibrary\steamapps\common\Sakura no Uta -To Dance Over the Cherry Blossoms- Demo")
ARCHIVE = "sakuranouta_demo.pfs"
SOURCE = BASE / "EXTRACTED" / ARCHIVE
OUT = BASE / "EXTRACTED" / "decoded"
NAMES = [
    "system.ini",
    "script.ini",
    "system/init.lua",
    "system/msg/lang.lua",
    "system/extend/user/langselect.lua",
    "script/gamestart.ast",
]


def decode(data: bytes, key: bytes) -> bytes:
    return bytes(value ^ key[i % len(key)] for i, value in enumerate(data))


def decode_text(data: bytes) -> tuple[str, str]:
    for encoding in ("utf-8", "cp932"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    raise ValueError("Decoded resource is neither valid UTF-8 nor CP932")


def main() -> None:
    key = read_decryption_key(ROOT / ARCHIVE)
    if key is None:
        raise ValueError(f"Archive does not use an index key: {ARCHIVE}")
    report = []
    for name in NAMES:
        source = (SOURCE / name).read_bytes()
        data = decode(source, key)
        text, encoding = decode_text(data)
        if name.endswith(".ast") and not text.startswith("astver = 2.0\r\n"):
            raise ValueError(f"Unexpected AST header in {name}")
        if decode(data, key) != source:
            raise ValueError(f"Round-trip verification failed: {name}")
        target = OUT / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        report.append({
            "name": name,
            "archive": ARCHIVE,
            "encoding": encoding,
            "size": len(data),
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "decoded_sha256": hashlib.sha256(data).hexdigest(),
            "output": str(target.relative_to(BASE)),
            "prefix": text[:160],
        })
        preview = text[:120].encode("ascii", "backslashreplace").decode("ascii")
        print(f"{name}: {encoding}, {len(data)} bytes\n{preview}")
    report_path = BASE / "REPORTS" / "decode_probe.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Index SHA-1 / stream key: {key.hex()}")
    print(f"Verified {len(report)} resources; report: {report_path}")


if __name__ == "__main__":
    main()
