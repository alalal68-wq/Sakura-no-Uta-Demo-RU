"""Apply reviewed story batches without overwriting differing manual edits."""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DATABASE = BASE / "TRANSLATION" / "translation_database.csv"
BATCHES = BASE / "TRANSLATION" / "BATCHES"
REPORT = BASE / "REPORTS" / "story_batches_applied.json"
KEYS = ("archive", "file", "block", "location")


def main() -> None:
    with DATABASE.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        rows = list(reader)
    targets = {tuple(row[key] for key in KEYS): row for row in rows}
    stats = Counter()
    batch_reports = []
    for path in sorted(BATCHES.glob("*.csv")):
        batch_count = 0
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            missing_fields = set(KEYS + ("ru", "notes")) - set(reader.fieldnames or [])
            if missing_fields:
                raise ValueError(f"Missing columns in {path}: {sorted(missing_fields)}")
            for source in reader:
                key = tuple(source[key] for key in KEYS)
                if key not in targets:
                    raise ValueError(f"Unknown source record in {path}: {key}")
                target = targets[key]
                intentionally_empty = source["ru"] == "__EMPTY__"
                russian = "" if intentionally_empty else source["ru"]
                if not russian and not intentionally_empty:
                    raise ValueError(f"Empty translation in {path}: {key}")
                if target["status"] == "TECHNICAL":
                    raise ValueError(f"Technical record cannot be translated: {key}")
                if target["ru"] and target["ru"] != russian:
                    raise ValueError(f"Conflicting existing translation at {key}")
                target["ru"] = russian
                if target["status"] != "TESTED":
                    target["status"] = "REVIEWED"
                if source["notes"] and not target["notes"]:
                    target["notes"] = ("EMPTY_LITERAL: " if intentionally_empty else "") + source["notes"]
                stats["applied_records"] += 1
                batch_count += 1
        batch_reports.append({"file": path.name, "records": batch_count})
        stats["batches"] += 1
    with DATABASE.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    result = {
        "batches": batch_reports,
        "applied_records": stats["applied_records"],
        "database_statuses": dict(Counter(row["status"] for row in rows)),
        "database_sha256": hashlib.sha256(DATABASE.read_bytes()).hexdigest(),
    }
    REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
