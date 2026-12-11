"""Decode all previously extracted script and configuration resources."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from decode_probe import decode, decode_text
from list_pfs import read_decryption_key

BASE = Path(__file__).resolve().parents[1]
ROOT = Path(r"D:\SteamLibrary\steamapps\common\Sakura no Uta -To Dance Over the Cherry Blossoms- Demo")
SOURCE_REPORT = BASE / "REPORTS" / "extracted_scripts_manifest.json"
OUT = BASE / "EXTRACTED" / "decoded"
REPORT = BASE / "REPORTS" / "decoded_resources_manifest.json"
TEXT_SUFFIXES = {".ini", ".lua", ".ast", ".tbl", ".iet"}


def main() -> None:
    manifest = json.loads(SOURCE_REPORT.read_text(encoding="utf-8"))
    keys = {}
    report = []
    for entry in manifest:
        archive = entry["archive"]
        if archive not in keys:
            keys[archive] = read_decryption_key(ROOT / archive)
        key = keys[archive]
        source_path = BASE / entry["extracted"]
        source = source_path.read_bytes()
        if len(source) != entry["size"]:
            raise ValueError(f"Source size changed: {source_path}")
        data = source if key is None else decode(source, key)
        suffix = Path(entry["name"]).suffix.lower()
        encoding = None
        if suffix in TEXT_SUFFIXES:
            text, encoding = decode_text(data)
            if suffix == ".ast" and not text.startswith("astver = 2.0\r\n"):
                raise ValueError(f"Unexpected AST header: {entry['name']}")
            if suffix == ".tbl" and not text.startswith(("lang =", "lang=", "init =", "init=")):
                raise ValueError(f"Unexpected table header: {entry['name']}")
        elif suffix == ".asb":
            if not data.startswith(b"ASB\0"):
                raise ValueError(f"Unexpected ASB header: {entry['name']}")
        else:
            raise ValueError(f"Unsupported resource type: {entry['name']}")
        if key is not None and decode(data, key) != source:
            raise ValueError(f"Round-trip verification failed: {entry['name']}")
        target = OUT / archive / Path(*entry["name"].split("\\"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        report.append({
            "name": entry["name"],
            "archive": archive,
            "source": entry["extracted"],
            "output": str(target.relative_to(BASE)),
            "transform": "none" if key is None else "xor-sha1-index",
            "encoding": encoding,
            "size": len(data),
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "decoded_sha256": hashlib.sha256(data).hexdigest(),
        })
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Decoded and verified {len(report)} resources")
    print("Archives:", dict(Counter(e["archive"] for e in report)))
    print("Transforms:", dict(Counter(e["transform"] for e in report)))
    print("Encodings:", dict(Counter(e["encoding"] or "binary" for e in report)))
    print(f"Report: {REPORT}")


if __name__ == "__main__":
    main()
