"""Extract a bounded allowlist of script/config/font resources from PFS files."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(r"D:\SteamLibrary\steamapps\common\Sakura no Uta -To Dance Over the Cherry Blossoms- Demo")
BASE = Path(__file__).resolve().parents[1]
REPORT = BASE / "REPORTS" / "pfs_index.json"
OUT = BASE / "EXTRACTED"


def main() -> None:
    entries = json.loads(REPORT.read_text(encoding="utf-8"))
    wanted = [e for e in entries if Path(e["name"]).suffix.lower() in {".ini", ".lua", ".ast", ".asb", ".tbl", ".iet"}]
    # These are only textual/binary scripts and configuration, never media payloads.
    if sum(e["size"] for e in wanted) > 128 * 1024 * 1024:
        raise RuntimeError("Unexpectedly large script/config extraction batch")
    handles = {}
    manifest = []
    try:
        for e in wanted:
            archive = e["archive"]
            if archive not in handles:
                handles[archive] = (ROOT / archive).open("rb")
            f = handles[archive]
            f.seek(e["offset"])
            data = f.read(e["size"])
            if len(data) != e["size"]:
                raise EOFError(e["name"])
            target = OUT / archive / Path(*e["name"].split("\\"))
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists() or target.read_bytes() != data:
                target.write_bytes(data)
            manifest.append({**e, "extracted": str(target.relative_to(BASE)), "header_hex": data[:16].hex()})
    finally:
        for f in handles.values():
            f.close()
    (BASE / "REPORTS" / "extracted_scripts_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Extracted {len(manifest)} small resources, {sum(e['size'] for e in wanted)} bytes")


if __name__ == "__main__":
    main()
