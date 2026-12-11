"""Apply the reviewed Russian translation of the first twelve opening blocks."""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DATABASE = BASE / "TRANSLATION" / "translation_database.csv"
SUBSET = BASE / "TRANSLATION" / "pilot_opening_ru.csv"
REPORT = BASE / "REPORTS" / "pilot_opening_translation.json"
FILE = "script/00_op_01_1.ast"
ARCHIVE = "sakuranouta_demo.pfs"

TEXT = {}  # таблица перевода удалена из публичной версии


def main() -> None:
    with DATABASE.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        rows = list(reader)
    subset = []
    for row in rows:
        if row["archive"] != ARCHIVE or row["file"] != FILE:
            continue
        key = (row["block"], row["location"])
        if key in TEXT:
            russian = TEXT[key]
            note = "Перевод и редактура по JA/EN и полному блоку. Пробелы на стыках сегментов намеренны."
        elif row["kind"] == "savetitle" and row["block"] == "0001_00001":
            russian = "Вступление"
            note = "Название начальной сцены для сохранения."
        else:
            continue
        if row["ru"] and row["ru"] != russian:
            raise ValueError(f"Manual translation differs: {row['id']}")
        row["ru"] = russian
        if row["status"] != "TESTED":
            row["status"] = "REVIEWED"
        row["notes"] = row["notes"] or note
        subset.append({name: row[name] for name in ("id", "block", "location", "kind", "ja", "en", "ja_block", "en_block", "ru", "status", "notes")})
    if len(subset) != 17:
        raise ValueError(f"Expected 17 opening records, got {len(subset)}")
    with DATABASE.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with SUBSET.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(subset[0]))
        writer.writeheader()
        writer.writerows(subset)
    result = {
        "file": FILE,
        "blocks": 12,
        "records": len(subset),
        "text_segments": sum(row["kind"] == "ast_text" for row in subset),
        "save_titles": sum(row["kind"] == "savetitle" for row in subset),
        "database_statuses": dict(Counter(row["status"] for row in rows)),
        "database_sha256": hashlib.sha256(DATABASE.read_bytes()).hexdigest(),
    }
    REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
