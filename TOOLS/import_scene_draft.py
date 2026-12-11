"""Turn a hand-reviewed block/segments TSV draft into an exclusively new CSV batch."""
from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scene")
    parser.add_argument("draft", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--archive", help="Original source archive; default is latest effective version")
    args = parser.parse_args()
    with (BASE / "TRANSLATION/translation_database.csv").open(encoding="utf-8", newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if r["file"] == args.scene and r["kind"] in {"ast_text", "ast_select"}]
    if not rows:
        raise ValueError(f"No story text records: {args.scene}")
    archive = args.archive or max(r["archive"] for r in rows)
    rows = [r for r in rows if r["archive"] == archive]
    if not rows:
        raise ValueError(f"No records in requested archive: {archive}")
    result = []
    seen = set()
    for line, raw in enumerate(args.draft.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not raw.strip():
            continue
        block, *translations = raw.split("\t")
        if block in seen:
            raise ValueError(f"Duplicate draft block: {block}")
        seen.add(block)
        targets = sorted((r for r in rows if r["block"] == block), key=lambda r: int(re.search(r"\[(\d+)\]$", r["location"])[1]))
        if len(targets) != len(translations):
            raise ValueError(f"Line {line}, {block}: expected {len(targets)} segments, got {len(translations)}")
        for row, translation in zip(targets, translations):
            if row["status"] != "TODO" or row["ru"]:
                raise ValueError(f"Existing translation must not be duplicated: {block}:{row['location']}")
            if not translation.strip():
                raise ValueError(f"Blank translation: {block}:{row['location']}")
            result.append({k: row[k] for k in ("archive", "file", "block", "location")} | {
                "ru": translation,
                "notes": "Перевод и редактура по полному JA-блоку и контексту сцены; EN вспомогательный. Пробелы между сегментами намеренны."})
    with args.output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("archive", "file", "block", "location", "ru", "notes"))
        writer.writeheader()
        writer.writerows(result)
    print(f"Created {args.output.name}: {len(result)} missing records in {len(seen)} complete blocks")


if __name__ == "__main__":
    main()
