"""Inventory extracted artwork and declarative widget clips without executing Lua."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

from extract_translation import DataParser, named

BASE = Path(__file__).resolve().parents[1]


def tables(node, path=()):
    if node.kind != "table":
        return
    yield path, node
    for field in node.fields:
        key = str(field.key.value) if field.key else str(field.position)
        yield from tables(field.value, path + (key,))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("extracted", type=Path)
    args = parser.parse_args()
    args.extracted = args.extracted.resolve()
    manifest = json.loads((args.extracted / "manifest.json").read_text(encoding="utf-8"))
    widgets = defaultdict(list)
    for source in sorted((BASE / "EXTRACTED/decoded").glob("*/system/table/*_en.tbl")):
        for root_name, root in DataParser(source.read_text(encoding="utf-8")).parse().items():
            for path, node in tables(root, (root_name,)):
                values = named(node)
                file_node = values.get("file")
                if file_node is None or file_node.kind != "string":
                    continue
                name = file_node.value.replace("\\", "/")
                if not name.endswith(".png"):
                    name += ".png"
                if not name.startswith("pc/"):
                    name = "pc/en/" + name
                fields = {k: v.value for k, v in values.items()
                          if k in {"name", "id", "x", "y", "w", "h", "cx", "cy", "cw", "ch", "dir"}
                          or k.startswith("clip")}
                widgets[name].append({"table": str(source.relative_to(BASE)), "path": ".".join(path), **fields})
    result = []
    for entry in manifest:
        source = BASE / entry["output"]
        if hashlib.sha256(source.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"Original extraction changed: {source}")
        if source.suffix.lower() == ".png":
            with Image.open(source) as image:
                image.load()
                info = {"width": image.width, "height": image.height, "mode": image.mode,
                        "alpha_bbox": image.convert("RGBA").getchannel("A").getbbox()}
        else:
            info = {"width": None, "height": None, "mode": "SIDECAR", "alpha_bbox": None}
        name = entry["name"]
        stem = Path(name).stem
        graphic_only = (name.startswith("pc/en/blog/") or stem.startswith("bt_page")
                        or stem in {"bg", "bt_mw", "slider_bg", "spip", "dummy", "bt_lock", "bt_left", "bt_right",
                                    "tb_left", "tb_right", "tb_bg", "tb_mask", "dockarea", "mw", "ma02", "name", "next", "novel", "spin01", "p"})
        classification = "NO_TRANSLATABLE_LABEL" if graphic_only else "NEEDS_MANUAL_TEXT_REVIEW"
        result.append({**entry, **info, "classification": classification, "widgets": widgets.get(name, [])})
    output = {"source_manifest": str((args.extracted / "manifest.json").relative_to(BASE)),
              "resources": result, "counts": dict(Counter(r["classification"] for r in result)),
              "runtime_status": "NOT_TESTED"}
    (BASE / "REPORTS/ui_asset_inventory.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    with (BASE / "REPORTS/ui_asset_inventory.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("name", "width", "height", "mode", "classification", "widget_references", "sha256"))
        for row in result:
            writer.writerow((row["name"], row["width"], row["height"], row["mode"], row["classification"], len(row["widgets"]), row["sha256"]))
    print(json.dumps({"resources": len(result), "counts": output["counts"]}, indent=2))
    for row in result:
        if row["name"] in {"pc/en/mw/" + p + ".png" for p in ("bt_config", "bt_voice", "tb_config", "tb_qsave", "bt_auto", "bt_close", "bt_skip", "bt_yes", "dialog", "mw_help")}:
            print(json.dumps({"name": row["name"], "size": [row["width"], row["height"]], "widgets": row["widgets"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
