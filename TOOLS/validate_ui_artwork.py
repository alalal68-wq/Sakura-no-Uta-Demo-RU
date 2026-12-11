"""Validate opt-in Russian artwork without touching the original game archives."""
from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path, PurePosixPath

from PIL import Image, ImageChops, ImageDraw

BASE = Path(__file__).resolve().parents[1]
MANIFEST = BASE / "TRANSLATION/UI/manifest.json"
REVIEW = BASE / "TRANSLATION/UI/visual_review.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def local_path(value, directory):
    path = (BASE / value).resolve()
    if not path.is_relative_to(directory.resolve()):
        raise ValueError(f"UI path outside allowed directory: {value}")
    return path


def validate_pixels(original_data, translated_data, entry):
    with Image.open(io.BytesIO(original_data)) as image:
        if image.format != "PNG":
            raise ValueError(f"Source is not PNG: {entry['name']}")
        original = image.convert("RGBA")
    with Image.open(io.BytesIO(translated_data)) as image:
        image.load()
        if image.format != "PNG" or image.mode != "RGBA":
            raise ValueError(f"Expected RGBA PNG: {entry['name']}")
        translated = image.copy()
    size = (entry["width"], entry["height"])
    if original.size != size or translated.size != size or entry["mode"] != "RGBA":
        raise ValueError(f"Sprite dimensions/mode changed: {entry['name']}")
    mask = Image.new("L", size)
    draw = ImageDraw.Draw(mask)
    if not entry["regions"]:
        raise ValueError(f"No documented label regions: {entry['name']}")
    for region in entry["regions"]:
        box = region["box"]
        if len(box) != 4 or any(type(v) is not int for v in box):
            raise ValueError("Invalid label rectangle")
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= size[0] and 0 <= y0 < y1 <= size[1]):
            raise ValueError("Label rectangle outside sprite")
        if not re.search("[А-Яа-яЁё]", region["ru"]):
            raise ValueError("Label has no Russian translation")
        if region["font_size"] < 4:
            raise ValueError("Invalid font size")
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=255)
    outside = ImageChops.invert(mask)
    blank = Image.new("RGBA", size)
    if Image.composite(original, blank, outside).tobytes() != Image.composite(translated, blank, outside).tobytes():
        raise ValueError(f"Pixels outside label regions changed: {entry['name']}")
    if original.tobytes() == translated.tobytes():
        raise ValueError(f"Unchanged UI resource: {entry['name']}")
    return {"dimensions_unchanged": True, "pixels_outside_labels_unchanged": True,
            "regions": len(entry["regions"]), "minimum_font_size": min(r["font_size"] for r in entry["regions"])}


def load_reviewed_artwork():
    if not MANIFEST.exists():
        return [], None
    raw = MANIFEST.read_bytes()
    manifest = json.loads(raw)
    if manifest["schema"] != 1:
        raise ValueError("Unknown UI manifest schema")
    inventory_data = (BASE / "REPORTS/ui_asset_inventory.json").read_bytes()
    if digest(inventory_data) != manifest["source_inventory_sha256"]:
        raise ValueError("UI source inventory changed")
    inventory = json.loads(inventory_data)
    sources = {(r["archive"], r["name"]): r for r in inventory["resources"]}
    review = json.loads(REVIEW.read_text(encoding="utf-8")) if REVIEW.exists() else {"resources": []}
    approvals = {r["name"]: r for r in review["resources"]}
    if len(approvals) != len(review["resources"]):
        raise ValueError("Duplicate visual review entries")
    results = []
    seen = set()
    for entry in manifest["resources"]:
        name = entry["name"]
        canonical = PurePosixPath(name)
        if not name.startswith("pc/en/") or "\\" in name or canonical.as_posix() != name or ".." in canonical.parts or canonical.suffix != ".png":
            raise ValueError(f"Noncanonical English-branch UI path: {name}")
        if name.casefold() in seen:
            raise ValueError(f"Duplicate UI path: {name}")
        seen.add(name.casefold())
        source_entry = sources[(entry["source_archive"], name)]
        if entry["source"] != source_entry["output"] or entry["source_sha256"] != source_entry["sha256"]:
            raise ValueError(f"UI source provenance mismatch: {name}")
        source = local_path(entry["source"], BASE / "EXTRACTED")
        target = local_path(entry["output"], BASE / "TRANSLATION/UI/resources")
        if target.relative_to(BASE / "TRANSLATION/UI/resources").as_posix() != name:
            raise ValueError(f"UI output path mismatch: {name}")
        original, translated = source.read_bytes(), target.read_bytes()
        if digest(original) != entry["source_sha256"] or digest(translated) != entry["sha256"]:
            raise ValueError(f"UI image hash mismatch: {name}")
        checks = validate_pixels(original, translated, entry)
        approval = approvals.get(name)
        if approval is None or approval["status"] != "OFFLINE_VISUAL_PASS":
            continue
        if approval["sha256"] != entry["sha256"] or approval["source_sha256"] != entry["source_sha256"]:
            raise ValueError(f"Stale visual review: {name}")
        results.append((entry, translated, checks))
    unknown = set(approvals) - {r["name"] for r in manifest["resources"]}
    if unknown:
        raise ValueError(f"Review references absent UI resources: {sorted(unknown)}")
    return results, {"manifest_sha256": digest(raw), "review_sha256": digest(REVIEW.read_bytes()) if REVIEW.exists() else None,
                     "approved_files": len(results), "pending_files": len(manifest["resources"]) - len(results),
                     "runtime_status": "NOT_TESTED"}


def main():
    resources, metadata = load_reviewed_artwork()
    print(json.dumps({"status": "PASS", "artwork": metadata,
                      "resources": [{"name": r["name"], **checks} for r, _, checks in resources]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
