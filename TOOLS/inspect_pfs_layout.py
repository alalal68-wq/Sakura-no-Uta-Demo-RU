"""Inspect archive index boundaries and validate small embedded resources."""
import json
import struct
from pathlib import Path

ROOT = Path(r"D:\SteamLibrary\steamapps\common\Sakura no Uta -To Dance Over the Cherry Blossoms- Demo")
BASE = Path(__file__).resolve().parents[1]
entries = json.loads((BASE / "REPORTS" / "pfs_index.json").read_text(encoding="utf-8"))
for archive in sorted({e["archive"] for e in entries}):
    items = sorted((e for e in entries if e["archive"] == archive), key=lambda e: e["offset"])
    path = ROOT / archive
    with path.open("rb") as f:
        index_size = items[0]["offset"] - 7
        count = len(items)
        data_start = items[0]["offset"]
        print(archive, "index_size", index_size, "data_start", data_start, "first_payload", items[0]["offset"], items[0]["name"])
        gaps = []
        prev = data_start
        for e in items:
            if e["offset"] != prev:
                gaps.append((prev, e["offset"], e["name"]))
            prev = e["offset"] + e["size"]
        print("gaps", gaps[:5], "gap_count", len(gaps), "last_end", prev, "file_size", path.stat().st_size)
    for e in items:
        if e["name"].lower().endswith((".ini", ".lua", ".ast", ".asb", ".tbl")):
            print("text boundary", e["name"], e["offset"], e["size"])
            break
print("pf6 names", [e["name"] for e in entries if e["archive"].endswith(".002")])
