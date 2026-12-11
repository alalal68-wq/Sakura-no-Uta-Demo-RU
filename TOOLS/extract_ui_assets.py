"""Extract UI artwork to a new evidence directory, never into the tool directory."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

from list_pfs import read_archive

BASE = Path(__file__).resolve().parents[1]


def main():
    baseline = json.loads((BASE / "BACKUP/game_dir_baseline_manifest.json").read_text(encoding="utf-8"))
    game = Path(baseline["game_dir"])
    stamp = dt.datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%z")
    output = BASE / "EXTRACTED" / ("ui_originals_" + stamp)
    output.mkdir()
    manifest = []
    for archive in sorted(game.glob("sakuranouta_demo.pfs*")):
        if archive.name.endswith(".003"):
            continue
        entries, index, magic = read_archive(archive)
        key = hashlib.sha1(index).digest()
        with archive.open("rb") as stream:
            for entry in entries:
                name = entry["name"].replace("\\", "/")
                if not name.startswith("pc/en/"):
                    continue
                stream.seek(entry["offset"])
                encrypted = stream.read(entry["size"])
                data = bytes(v ^ key[i % 20] for i, v in enumerate(encrypted)) if magic == b"pf8" else encrypted
                target = output / archive.name / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as out:
                    out.write(data)
                if target.suffix == ".png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise ValueError(f"UI image is not PNG: {name}")
                manifest.append({"archive": archive.name, "name": name, "output": str(target.relative_to(BASE)),
                                 "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)
    print("Extracted UI resources:", len(manifest))


if __name__ == "__main__":
    main()
