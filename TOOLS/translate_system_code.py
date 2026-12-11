"""Apply reviewed Russian translations to Japanese literals in system code."""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DATABASE = BASE / "TRANSLATION" / "translation_database.csv"
SUBSET = BASE / "TRANSLATION" / "system_code_ru.csv"
REPORT = BASE / "REPORTS" / "system_code_translation.json"

EXACT = {}  # таблица перевода удалена из публичной версии

WA = {}  # таблица перевода удалена из публичной версии

GA = {}  # таблица перевода удалена из публичной версии

WO = {}  # таблица перевода удалена из публичной версии

OTHER_FRAGMENTS = {}  # таблица перевода удалена из публичной версии

TITLEFLAGS = {}  # таблица перевода удалена из публичной версии

TECHNICAL_ACTIONS = set()  # таблица перевода удалена из публичной версии


def translate(text: str) -> str | None:
    if text in EXACT:
        return EXACT[text]
    if text in TITLEFLAGS:
        return TITLEFLAGS[text]
    leading = " " if text.startswith(" ") else ""
    stripped = text.lstrip(" ")
    if stripped[:1] in {"は", "く"} and stripped[1:] in WA:
        return leading + ": " + WA[stripped[1:]]
    return GA.get(text) or WO.get(text) or OTHER_FRAGMENTS.get(text)


def technical(row: dict[str, str]) -> bool:
    if row["file"] == "system/image/image_act.lua" and row["ja"] in TECHNICAL_ACTIONS:
        return True
    return (row["file"], row["ja"]) in {
        ("system/ui/config.lua", "裸パッチ.ini"),
        ("system/image/boot.lua", "あいうえおかきくけこ"),
        ("system/ui/dialog.lua", "相方不在"),
    }


def main() -> None:
    with DATABASE.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        rows = list(reader)
    subset = []
    missing = []
    for row in rows:
        if row["kind"] != "code_japanese":
            continue
        if technical(row):
            russian = row["ja"]
            status = "TECHNICAL"
            note = "Служебный ключ, имя файла или строка метрик; не переводить."
        else:
            russian = translate(row["ja"])
            status = "REVIEWED"
            note = "Ручной перевод системного сообщения; см. исходный файл и строку."
        if russian is None:
            missing.append({"file": row["file"], "line": row["line"], "ja": row["ja"]})
            continue
        if row["ru"] and row["ru"] != russian:
            raise ValueError(f"Manual translation differs: {row['id']}")
        row["ru"] = russian
        if row["status"] != "TESTED":
            row["status"] = status
        row["notes"] = row["notes"] or note
        subset.append({key: row[key] for key in ("id", "file", "location", "ja", "ru", "status", "notes")})
    if missing:
        (BASE / "REPORTS" / "system_code_missing.json").write_text(json.dumps(missing, ensure_ascii=False, indent=2), encoding="utf-8")
        raise ValueError(f"Unmapped system strings: {len(missing)}; see system_code_missing.json")
    if len(subset) != 439:
        raise ValueError(f"Expected 439 code records, got {len(subset)}")
    (BASE / "REPORTS" / "system_code_missing.json").unlink(missing_ok=True)
    with DATABASE.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with SUBSET.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(subset[0]))
        writer.writeheader()
        writer.writerows(subset)
    result = {
        "translated_code_records": len(subset),
        "reviewed": sum(row["status"] == "REVIEWED" for row in subset),
        "technical": sum(row["status"] == "TECHNICAL" for row in subset),
        "database_statuses": dict(Counter(row["status"] for row in rows)),
        "database_sha256": hashlib.sha256(DATABASE.read_bytes()).hexdigest(),
    }
    REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
