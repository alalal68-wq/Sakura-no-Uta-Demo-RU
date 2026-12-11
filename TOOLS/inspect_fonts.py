"""Inspect Cyrillic coverage of embedded fonts without modifying game files."""
from __future__ import annotations

import hashlib
import json
from io import BytesIO
from pathlib import Path

from fontTools.ttLib import TTFont

from decode_probe import decode
from list_pfs import read_decryption_key

BASE = Path(__file__).resolve().parents[1]
ROOT = Path(r"D:\SteamLibrary\steamapps\common\Sakura no Uta -To Dance Over the Cherry Blossoms- Demo")
ARCHIVE = "sakuranouta_demo.pfs"
REPORT = BASE / "REPORTS" / "font_cyrillic_report.json"
RUSSIAN = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯабвгдеёжзийклмнопрстуфхцчшщъыьэюя"
PUNCTUATION = "–—«»…"


def main() -> None:
    entries = json.loads((BASE / "REPORTS" / "pfs_index.json").read_text(encoding="utf-8"))
    fonts = [e for e in entries if e["archive"] == ARCHIVE and Path(e["name"]).suffix.lower() in {".ttf", ".otf"}]
    key = read_decryption_key(ROOT / ARCHIVE)
    if key is None:
        raise ValueError("Expected an encrypted pf8 archive")
    report = []
    with (ROOT / ARCHIVE).open("rb") as archive:
        for entry in fonts:
            archive.seek(entry["offset"])
            source = archive.read(entry["size"])
            if len(source) != entry["size"]:
                raise EOFError(entry["name"])
            data = decode(source, key)
            stream = BytesIO(data)
            font = TTFont(stream, lazy=True)
            try:
                cmap = font.getBestCmap() or {}
                missing = sorted(set(map(ord, RUSSIAN + PUNCTUATION)) - set(cmap))
                names = font["name"]
                family = names.getDebugName(1)
                subfamily = names.getDebugName(2)
                result = {
                    "name": entry["name"],
                    "offset": entry["offset"],
                    "size": entry["size"],
                    "decoded_sha256": hashlib.sha256(data).hexdigest(),
                    "sfnt_version": font.sfntVersion,
                    "family": family,
                    "subfamily": subfamily,
                    "glyph_count": int(font["maxp"].numGlyphs),
                    "cyrillic_codepoints": sum(0x0400 <= codepoint <= 0x052F for codepoint in cmap),
                    "required_count": len(set(map(ord, RUSSIAN + PUNCTUATION))),
                    "missing": missing,
                    "missing_characters": "".join(chr(codepoint) for codepoint in missing),
                    "russian_complete": not missing,
                }
                report.append(result)
                print(f"{entry['name']}: family={family!r}, Cyrillic={result['cyrillic_codepoints']}, missing={len(missing)}")
            finally:
                font.close()
                stream.close()
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Inspected {len(report)} fonts; report: {REPORT}")


if __name__ == "__main__":
    main()
