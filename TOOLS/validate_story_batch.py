"""Validate a story batch and its complete contextual AST blocks without writing the DB."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from build_translation_patch import translate_ast

BASE = Path(__file__).resolve().parents[1]
KEYS = ("archive", "file", "block", "location")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("batch", type=Path)
    args = parser.parse_args()
    database = BASE / "TRANSLATION/translation_database.csv"
    with database.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    targets = {tuple(r[k] for k in KEYS): r for r in rows}
    if len(targets) != len(rows) or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate database identity")
    with args.batch.open(encoding="utf-8-sig", newline="") as stream:
        incoming = list(csv.DictReader(stream))
    seen = set()
    touched = set()
    new_ids = []
    for entry in incoming:
        if None in entry or any(v is None for v in entry.values()):
            raise ValueError(f"Malformed CSV: {entry}")
        key = tuple(entry[k] for k in KEYS)
        if key in seen:
            raise ValueError(f"Duplicate batch target: {key}")
        seen.add(key)
        if key not in targets:
            raise ValueError(f"Unknown batch target: {key}")
        row = targets[key]
        ru = "" if entry["ru"] == "__EMPTY__" else entry["ru"]
        if not ru.strip() and entry["ru"] != "__EMPTY__":
            raise ValueError(f"Blank batch target: {key}")
        if "�" in ru or re.fullmatch(r"(?:TODO|TBD|тест|заглушка)", ru, re.I):
            raise ValueError(f"Placeholder/invalid translation: {key}")
        if row["status"] == "TECHNICAL":
            raise ValueError(f"Technical target: {key}")
        if row["ru"] and row["ru"] != ru:
            raise ValueError(f"Would overwrite an existing translation: {key}")
        if row["status"] == "TODO":
            new_ids.append(row["id"])
        row["ru"] = ru
        row["status"] = "REVIEWED"
        if entry["ru"] == "__EMPTY__":
            row["notes"] = "EMPTY_LITERAL: " + entry["notes"]
        touched.add((row["archive"], row["file"]))
    contexts = []
    stats = Counter()
    for archive, file in sorted(touched):
        local = [r for r in rows if (r["archive"], r["file"]) == (archive, file)]
        active = [r for r in local if r["status"] in {"REVIEWED", "TESTED"} and r["ru"]]
        original = (BASE / "EXTRACTED/decoded" / archive / file).read_bytes().decode("utf-8")
        _, changes = translate_ast(archive, file, original, local, active)
        stats.update(changes)
        groups = defaultdict(list)
        for row in local:
            if row["kind"] in {"ast_text", "ast_select"}:
                groups[(row["block"], row["kind"])].append(row)
        for (block, kind), items in groups.items():
            items.sort(key=lambda r: int(re.search(r"\[(\d+)\]$", r["location"])[1]))
            contexts.append({"archive": archive, "file": file, "block": block, "kind": kind,
                             "ja": items[0]["ja_block"], "en": items[0]["en_block"],
                             "ru": "".join(r["ru"] for r in items),
                             "statuses": dict(Counter(r["status"] for r in items))})
    report = {"status": "PASS_STRUCTURAL_NOT_RUNTIME", "batch": str(args.batch),
              "batch_sha256": hashlib.sha256(args.batch.read_bytes()).hexdigest(),
              "database_before_sha256": hashlib.sha256(database.read_bytes()).hexdigest(),
              "records": len(incoming), "newly_translated_ids": new_ids,
              "statistics": dict(stats), "complete_contexts_for_review": contexts}
    target = BASE / "REPORTS" / (args.batch.stem + "_validation.json")
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in {"complete_contexts_for_review", "newly_translated_ids"}}, ensure_ascii=False, indent=2))
    print("New records:", len(new_ids))


if __name__ == "__main__":
    main()
