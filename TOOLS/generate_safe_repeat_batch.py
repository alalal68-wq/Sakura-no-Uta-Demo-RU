"""Generate a repeat-translation batch only when each affected text block is complete."""
from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DATABASE = BASE / "TRANSLATION" / "translation_database.csv"
OUT = BASE / "TRANSLATION" / "BATCHES" / "0000_safe_repeats.csv"
REPORT = BASE / "REPORTS" / "safe_repeat_candidates.json"
ACTIVE = {"REVIEWED", "TESTED"}

REPEATS = {
    ("「……」", "“...”"): "«…»",
    ("「なんだ？」", "“What?”"): "«Что?»",
    ("「直哉……」", "“Naoya...”"): "«Наоя…»",
    ("風が吹く。", "The wind blows."): "Дует ветер.",
    ("「くっ……」", "“Kh...”"): "«Кх…»",
    ("「分かりました」", "“Very well.”"): "«Хорошо.»",
    ("", "."): ".",
    ("", ".”"): ".»",
    ("", "?”"): "?»",
    ("", "?!”"): "?!»",
    ("", "..."): "…",
}
SAVE_TITLES = {"ＯＰ": "Вступление", "第Ⅰ章": "Глава I", "第Ⅱ章": "Глава II"}


def main() -> None:
    with DATABASE.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    selected = {}
    for row in rows:
        if row["kind"] == "savetitle" and row["status"] == "TODO" and row["ja"] in SAVE_TITLES:
            selected[row["id"]] = SAVE_TITLES[row["ja"]]
        if row["kind"] in {"ast_text", "ast_select"} and row["status"] == "TODO" and (row["ja"], row["en"]) in REPEATS:
            selected[row["id"]] = REPEATS[(row["ja"], row["en"])]
    groups = defaultdict(list)
    for row in rows:
        if row["kind"] in {"ast_text", "ast_select"}:
            match = re.match(r"(.+)\[(\d+)\]$", row["location"])
            if match:
                groups[(row["archive"], row["file"], row["block"], match.group(1))].append(row)
    accepted = set()
    excluded = 0
    for group in groups.values():
        new = [row for row in group if row["id"] in selected]
        if not new:
            continue
        if all((row["status"] in ACTIVE and row["ru"]) or row["id"] in selected for row in group):
            accepted.update(row["id"] for row in new)
        else:
            excluded += len(new)
    output = []
    for row in rows:
        if row["kind"] == "savetitle" and row["id"] in selected:
            russian = selected[row["id"]]
            notes = "Единообразный заголовок сохранения; смысл не зависит от контекста."
        elif row["id"] in accepted:
            russian = selected[row["id"]]
            notes = "Однозначная повторяющаяся строка; вся текстовая группа заполнена."
        else:
            continue
        output.append({key: row[key] for key in ("archive", "file", "block", "location")} | {"ru": russian, "notes": notes})
    with OUT.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["archive", "file", "block", "location", "ru", "notes"])
        writer.writeheader()
        writer.writerows(output)
    result = {
        "records": len(output),
        "save_titles": sum(row["kind"] == "savetitle" and row["id"] in selected for row in rows),
        "text_repeats": len(accepted),
        "excluded_incomplete_text_records": excluded,
        "output": str(OUT.relative_to(BASE)),
    }
    REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
