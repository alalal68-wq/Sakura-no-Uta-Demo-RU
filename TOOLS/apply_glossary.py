"""Apply exact glossary names without overwriting reviewed manual edits."""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DATABASE = BASE / "TRANSLATION" / "translation_database.csv"
GLOSSARY = BASE / "TRANSLATION" / "glossary.csv"
REPORT = BASE / "REPORTS" / "glossary_application.json"

VARIANTS = {
    ("おやっさん", "Pops"): ("Старик", "Неформальное обращение к пожилому мужчине."),
    ("教師B", "Teacher"): ("Учитель", "В EN номер роли не отображается."),
    ("店主", "Shopowner"): ("Управляющий", "Фактический JA-ключ 店主; управляющий магазином."),
    ("バイトの子", "Part-timer"): ("Работник кафе", "Роль подтверждена контекстом кафе."),
    ("中里", "Guy Student A"): ("Ученик A", "Анонимная роль, не раскрывать фамилию."),
    ("中里", "Male Student A"): ("Ученик A", "Анонимная роль, не раскрывать фамилию."),
    ("フリッドマン", "Executor"): ("Фридман", "Выбрано имя из JA; EN использует Executor."),
    ("女子校生Z", "Girl Student C"): ("Ученица C", "Сохранена буква EN-роли."),
    ("女子校生X", "Girl Student A"): ("Ученица A", "Сохранена буква EN-роли."),
    ("女子校生Y", "Girl Student B"): ("Ученица B", "Сохранена буква EN-роли."),
    ("方相氏", "Housou"): ("Хосо", "Фактический JA-ключ 方相氏; не 方丈."),
    ("吹", "Olympia?"): ("Олимпия?", "Сохранён вопрос и скрытая идентичность персонажа."),
    ("関係者A", "Agent A"): ("Представитель А", "Безымянный представитель."),
    ("関係者B", "Agent B"): ("Представитель Б", "Безымянный представитель."),
    ("東浪見", "Male Student D"): ("Ученик D", "Анонимная роль, не раскрывать фамилию."),
    ("一宮", "Male Student B"): ("Ученик B", "Анонимная роль, не раскрывать фамилию."),
    ("霧乃", "Regular A"): ("Постоянный посетитель A", "Роль вместо скрытого имени."),
    ("常連客Ｂ", "Customer A"): ("Постоянный посетитель A", "Сохранена буква EN-роли."),
    ("常連客Ｃ", "Regular C"): ("Постоянный посетитель C", "Сохранена буква EN-роли."),
    ("常連客Ｄ", "Regular D"): ("Постоянный посетитель D", "Сохранена буква EN-роли."),
    ("常連客Ｂ", "Customer B"): ("Постоянный посетитель B", "Сохранена буква EN-роли."),
    ("常連客Ｅ", "Customer C"): ("Постоянный посетитель C", "Сохранена буква EN-роли."),
    ("常連客Ｂ", "Regular B"): ("Постоянный посетитель B", "Сохранена буква EN-роли."),
    ("トーマス", "Thomas the Good"): ("Добрый Томас", "Историческое прозвище."),
}


def main() -> None:
    with GLOSSARY.open(encoding="utf-8", newline="") as stream:
        glossary = {row["japanese"]: row for row in csv.DictReader(stream)}
    with DATABASE.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        rows = list(reader)
    stats = Counter()
    for row in rows:
        russian = None
        note = ""
        if row["kind"] == "speaker" and row["en"] == "???":
            russian = "???"
            note = "Скрытое имя намеренно не раскрывается."
        elif row["kind"] == "speaker" and (row["ja"], row["en"]) in VARIANTS:
            russian, note = VARIANTS[(row["ja"], row["en"])]
        elif row["kind"] == "speaker" and row["ja"] in glossary and row["en"] == glossary[row["ja"]]["english"]:
            russian = glossary[row["ja"]]["russian"]
            note = "Точная языковая пара; см. glossary.csv."
        elif row["kind"] == "table_extra" and row["ja"] in glossary:
            russian = glossary[row["ja"]]["russian"]
            note = "Имя из таблицы; см. glossary.csv."
        if russian is None:
            stats["unchanged"] += 1
            continue
        if row["ru"] and row["ru"] != russian:
            raise ValueError(f"Manual translation differs at {row['id']}")
        row["ru"] = russian
        if row["status"] != "TESTED":
            row["status"] = "REVIEWED"
        if not row["notes"]:
            row["notes"] = note
        stats["applied"] += 1
    with DATABASE.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    result = {
        "applied": stats["applied"],
        "unchanged": stats["unchanged"],
        "by_kind": dict(Counter(row["kind"] for row in rows if row["ru"])),
        "statuses": dict(Counter(row["status"] for row in rows)),
        "database_sha256": hashlib.sha256(DATABASE.read_bytes()).hexdigest(),
    }
    REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
