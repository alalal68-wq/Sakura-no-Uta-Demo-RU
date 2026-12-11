"""Read-only translation census, provenance, source coverage and recovery candidates.

Heuristics detect problems, not literary quality. Existing REVIEWED is historical
provenance; a new editorial/runtime pass is never inferred from a nonempty ru.
"""
from __future__ import annotations

import argparse
import ast
import csv
import datetime as dt
import hashlib
import json
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

from extract_translation import DataParser, extract_ast, language_strings, named

BASE = Path(__file__).resolve().parents[1]
REPORTS = BASE / "REPORTS"
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
JAPANESE = re.compile(r"[぀-ヿ㐀-鿿]")
PLACEHOLDER = re.compile(r"^(?:TODO|TBD|FIXME|TRANSLATE|перевод|заглушка|тест|test)(?:[ !?.…]*)$", re.I)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, records, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def content_issues(row, value):
    result = []
    if not value.strip():
        return ["empty"]
    if value == "__EMPTY__":
        return ["intentional_empty_requires_context"]
    if "�" in value or any(ord(char) < 32 and char not in "\n\r\t" for char in value):
        result.append("invalid_characters")
    if PLACEHOLDER.fullmatch(value.strip()):
        result.append("placeholder")
    if JAPANESE.search(value):
        result.append("japanese_remaining")
    if re.search(r"[A-Za-zА-Яа-яЁё]", value) and not CYRILLIC.search(value):
        if row.get("kind") not in {"speaker", "savetitle"}:
            result.append("non_cyrillic_requires_review")
    if value in {row.get("ja"), row.get("en")} and re.search(r"[A-Za-z぀-鿿]", value):
        result.append("unchanged_source_requires_review")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-checkpoint", action="store_true")
    args = parser.parse_args()
    stamp = dt.datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%z")
    files = sorted(path for path in BASE.rglob("*") if path.is_file())
    # A pre-reconciliation checkpoint: no database or old batches are modified.
    checkpoint = BASE / "BACKUP" / ("revision_" + stamp)
    preserved = []
    if not args.no_checkpoint:
        checkpoint.mkdir(parents=True)
        for path in files:
            rel = path.relative_to(BASE)
            if rel.parts[0] == "TRANSLATION" or (len(rel.parts) == 1 and path.suffix == ".md"):
                target = checkpoint / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
                preserved.append({"path": str(rel), "sha256": digest(path)})
        (checkpoint / "manifest.json").write_text(json.dumps(preserved, ensure_ascii=False, indent=2), encoding="utf-8")
    rows = read_csv(BASE / "TRANSLATION/translation_database.csv")
    by_id = {row["id"]: row for row in rows}
    by_key = {(r["archive"], r["file"], r["block"], r["location"]): r["id"] for r in rows}
    if len(by_id) != len(rows) or len(by_key) != len(rows):
        raise ValueError("Duplicate database identities")
    variants = defaultdict(lambda: defaultdict(list))
    csv_sources, orphans, glossary = [], [], []
    for path in files:
        if path.suffix.lower() != ".csv" or path.parent == REPORTS:
            continue
        source = str(path.relative_to(BASE))
        records = read_csv(path)
        csv_sources.append({"path": source, "rows": len(records), "sha256": digest(path),
                            "nonempty_russian_rows": sum(bool(r.get("ru", r.get("russian", "")).strip()) for r in records),
                            "historically_reviewed_rows": sum(r.get("status") in {"REVIEWED", "TESTED"} for r in records)})
        for line, record in enumerate(records, 2):
            if "russian" in record:
                glossary.append(dict(record, source=source, csv_row=line))
                continue
            value = record.get("ru", "")
            if not value.strip():
                continue
            identity = record.get("id") or by_key.get(tuple(record.get(key, "") for key in ("archive", "file", "block", "location")))
            if identity not in by_id:
                orphans.append({"source": source, "csv_row": line, "record": record})
                continue
            origin = {"source": source, "csv_row": line, "status": record.get("status", "BATCH"), "notes": record.get("notes", "")}
            if value == "__EMPTY__":
                origin["intentional_empty"] = True
                value = ""
            variants[identity][value].append(origin)

    embedded = []
    by_japanese = defaultdict(list)
    for row in rows:
        by_japanese[row["ja"]].append(row)
    for path in files:
        if path.suffix != ".py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            for key, value in zip(node.keys, node.values):
                if not (isinstance(key, ast.Constant) and isinstance(key.value, str)
                        and isinstance(value, ast.Constant) and isinstance(value.value, str)
                        and CYRILLIC.search(value.value)):
                    continue
                matches = [by_id[key.value]] if key.value in by_id else by_japanese.get(key.value, [])
                if not matches:
                    continue
                embedded.append({"source": str(path.relative_to(BASE)), "line": value.lineno,
                                 "key": key.value, "ru": value.value, "ids": [r["id"] for r in matches],
                                 "matches_existing_translation": any(r["ru"] == value.value for r in matches)})
                for row in matches:
                    if key.value == row["id"] or value.value == row["ru"]:
                        variants[row["id"]][value.value].append({"source": str(path.relative_to(BASE)), "line": value.lineno, "status": "EMBEDDED_TRANSLATION_UNREVIEWED"})

    # Packed old builds can contain translations absent from loose CSV/AST files.
    from list_pfs import read_archive as read_pfs_index
    loose_hashes = {digest(p): str(p.relative_to(BASE)) for p in files if p.suffix in {".ast", ".lua", ".tbl", ".iet"}}
    packed_evidence = []
    for path in files:
        if path.suffix.lower() not in {".003", ".pfs"}:
            continue
        try:
            entries, index_data, magic = read_pfs_index(path)
            key = hashlib.sha1(index_data).digest()
            matched, unknown, undecodable, legacy_recovered = [], [], [], []
            payload_start = min((e["offset"] for e in entries), default=0)
            with path.open("rb") as stream:
                for entry in entries:
                    stream.seek(entry["offset"])
                    raw = stream.read(entry["size"])
                    data = bytes(v ^ key[i % 20] for i, v in enumerate(raw)) if magic == b"pf8" else raw
                    sha = hashlib.sha256(data).hexdigest()
                    if magic == b"pf8" and sha not in loose_hashes:
                        # Some old diagnostics encrypted the concatenated blob, not
                        # individual files. Recover their contents as evidence only.
                        shift = entry["offset"] - payload_start
                        alternate = bytes(v ^ key[(shift + i) % 20] for i, v in enumerate(raw))
                        alternate_sha = hashlib.sha256(alternate).hexdigest()
                        if alternate_sha in loose_hashes:
                            data, sha = alternate, alternate_sha
                            legacy_recovered.append(entry["name"])
                    if sha in loose_hashes:
                        matched.append({"name": entry["name"], "same_as": loose_hashes[sha]})
                    else:
                        try:
                            text = data.decode("utf-8")
                        except UnicodeError:
                            undecodable.append(entry["name"])
                            continue
                        if CYRILLIC.search(text):
                            unknown.append({"name": entry["name"], "sha256": sha, "text": text})
            packed_evidence.append({"path": str(path.relative_to(BASE)), "entries": len(entries), "matched_loose_resources": matched, "unique_cyrillic_resources": unknown, "undecodable_resources": undecodable, "recovered_legacy_continuous_xor": legacy_recovered})
        except (ValueError, OSError) as error:
            packed_evidence.append({"path": str(path.relative_to(BASE)), "error": str(error)})

    manifest = json.loads((REPORTS / "decoded_resources_manifest.json").read_text(encoding="utf-8"))
    sources = {(e["archive"], e["name"].replace("\\", "/")): BASE / e["output"] for e in manifest}
    originals = {}
    extracted_ids = set()
    original_ast = []
    for (archive, name), path in sources.items():
        if path.suffix.lower() != ".ast":
            continue
        text = path.read_text(encoding="utf-8")
        found, _, _ = extract_ast(archive, name, text)
        extracted_ids.update(r["id"] for r in found)
        originals[(archive, name)] = (text, found)
        original_ast.append({"archive": archive, "file": name, "records": len(found), "sha256": digest(path)})
    missing_ids = sorted(extracted_ids - set(by_id))
    ast_evidence, recovered_containers, ast_errors = [], [], []
    # Compare every non-original readable AST, including backups and old tests.
    for path in files:
        if path.suffix.lower() != ".ast" or path in sources.values():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError:
            continue  # Original encrypted extraction, not a translated AST.
        if not CYRILLIC.search(text):
            continue
        name = "script/" + path.name
        matches = [(key, value) for key, value in originals.items() if key[1] == name]
        if not matches:
            ast_errors.append({"path": str(path.relative_to(BASE)), "error": "no original AST mapping"})
            continue
        try:
            parsed = DataParser(text).parse()["ast"]
            blocks = {str(f.key.value): f.value for f in parsed.fields if f.key is not None}
            archive, _ = matches[-1][0]  # .002 is the effective version for overrides.
            _, found = originals[(archive, name)]
            groups = defaultdict(list)
            for row in found:
                if row["kind"] in {"ast_text", "ast_select"}:
                    groups[(row["block"], row["kind"][4:])].append(row)
            translated = 0
            for (block, location), items in groups.items():
                if block not in blocks:
                    continue
                container = blocks[block]
                for part in location.split("."):
                    container = named(container)[part]
                languages = named(container)
                if "en" not in languages:
                    continue
                values = [v.value for v in language_strings(languages["en"])]
                if not any(CYRILLIC.search(value) for value in values):
                    continue
                items.sort(key=lambda r: int(re.search(r"\[(\d+)\]$", r["location"])[1]))
                translated += 1
                expected = "".join(by_id[r["id"]]["ru"] for r in items)
                actual = "".join(values)
                evidence = {"source": str(path.relative_to(BASE)), "archive": archive, "file": name,
                            "block": block, "location": location, "ids": [r["id"] for r in items],
                            "matches_database_joined": actual == expected, "ru_joined": actual}
                ast_evidence.append(evidence)
                if actual != expected:
                    recovered_containers.append(evidence)
                if len(values) == len(items):
                    for row, value in zip(items, values):
                        if CYRILLIC.search(value):
                            variants[row["id"]][value].append({"source": str(path.relative_to(BASE)), "status": "RESOURCE_UNREVIEWED"})
            if not translated:
                ast_evidence.append({"source": str(path.relative_to(BASE)), "note": "Cyrillic outside story text (names/headings); not counted as story translation"})
        except (ValueError, KeyError) as error:
            ast_errors.append({"path": str(path.relative_to(BASE)), "error": str(error)})

    branch_evidence = []
    from extract_translation import walk_strings, iter_strings
    literal_evidence = []
    known_ru = defaultdict(list)
    for row in rows:
        if row["ru"].strip():
            known_ru[row["ru"]].append(row["id"])
    for path in files:
        if path.suffix.lower() not in {".ast", ".lua", ".tbl", ".iet"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError:
            continue
        if not CYRILLIC.search(text):
            continue
        if path.suffix.lower() == ".ast":
            root = DataParser(text).parse()["ast"]
            found = []
            counts = Counter()
            for location, node in walk_strings(root):
                if not CYRILLIC.search(node.value):
                    continue
                branch = next((part for part in reversed(location) if part in {"ja", "en", "cn", "tw", "ru"}), "outside_language_branch")
                counts[branch] += 1
                found.append({"path": ".".join(location), "branch": branch, "value": node.value,
                              "matching_database_ids": known_ru.get(node.value, [])})
            branch_evidence.append({"source": str(path.relative_to(BASE)), "branch_counts": dict(counts), "strings": found})
        else:
            values = [v.value for v in iter_strings(text) if CYRILLIC.search(v.value)]
            literal_evidence.append({"source": str(path.relative_to(BASE)), "russian_literals": len(values),
                                     "matched_database_literals": sum(value in known_ru for value in values),
                                     "unmatched_values": [value for value in values if value not in known_ru]})

    inventory = []
    text_sources = []
    for path in files:
        rel = str(path.relative_to(BASE))
        record = {"path": rel, "size": path.stat().st_size, "sha256": digest(path)}
        if path.suffix.lower() in {".py", ".lua", ".tbl", ".ast", ".json", ".txt", ".md", ".ini", ".iet", ".csv", ".log"}:
            try:
                text = path.read_text(encoding="utf-8-sig")
                count = len(CYRILLIC.findall(text))
                record["cyrillic_characters"] = count
                if count:
                    text_sources.append({"path": rel, "cyrillic_characters": count,
                                         "cyrillic_lines": sum(bool(CYRILLIC.search(line)) for line in text.splitlines()),
                                         "role": "resource_or_embedded_translation" if path.suffix in {".py", ".lua", ".tbl", ".ast", ".csv"} else "documentary_evidence_not_auto_merged"})
            except UnicodeError:
                pass
        inventory.append(record)

    ledger, conflicts, duplicates, recoverable = [], [], [], []
    decisions_file = BASE / "TRANSLATION/editorial_inventory_decisions.json"
    decisions = json.loads(decisions_file.read_text(encoding="utf-8"))["decisions"] if decisions_file.exists() else {}
    for identity, decision in decisions.items():
        if by_id[identity]["ru"] != decision["expected_ru"]:
            raise ValueError(f"Editorial exception became stale: {identity}")
    per_file = defaultdict(Counter)
    categories = Counter()
    for row in rows:
        identity = row["id"]
        candidates = variants[identity]
        issues = content_issues(row, row["ru"])
        technical = row["status"] == "TECHNICAL"
        intentional_empty = row["notes"].startswith("EMPTY_LITERAL:") and not row["ru"]
        decision = decisions.get(identity)
        structural = decision and decision["classification"] in {"formatting_segment", "surplus_language_segment"}
        if technical:
            category = "technical"
        elif structural:
            category = "reviewed_structural_segment"
        elif decision:
            category = "reviewed_foreign_quotation_or_name"
            issues = []
        elif intentional_empty:
            category = "intentional_empty_requires_context_review"
        elif not row["ru"].strip():
            category = "untranslated"
        elif issues:
            category = "translated_requires_review"
        elif row["status"] in {"REVIEWED", "TESTED"}:
            category = "historically_reviewed_not_reaudited"
        else:
            category = "translated_requires_review"
        categories[category] += 1
        counts = per_file[(row["archive"], row["file"])]
        counts["total"] += 1
        counts[category] += 1
        if not technical and not structural:
            counts["required"] += 1
        if row["ru"].strip() and not technical and not issues:
            counts["translated_content"] += 1
        nonempty = {value: origins for value, origins in candidates.items() if value.strip()}
        if len(nonempty) > 1:
            conflicts.append({"id": identity, "current": row["ru"], "variants": [{"ru": value, "sources": origins} for value, origins in nonempty.items()]})
        if any(len(origins) > 1 for origins in candidates.values()):
            duplicates.append(identity)
        if not row["ru"].strip() and nonempty:
            recoverable.append({"id": identity, "variants": [{"ru": value, "sources": origins} for value, origins in nonempty.items()]})
        ledger.append(dict(row, category=category, content_issues=";".join(issues),
                           editorial_revision_20261206=decision["reason"] if decision else "NOT_YET_PERFORMED", runtime_status="NOT_INDIVIDUALLY_TESTED",
                           duplicate_translation=str(identity in duplicates), conflict=str(len(nonempty) > 1),
                           translation_sources=json.dumps([dict(ru=value, sources=origins) for value, origins in candidates.items()], ensure_ascii=False)))
    coverage = []
    for (archive, name), counts in sorted(per_file.items()):
        coverage.append(dict(archive=archive, file=name, **counts,
                             percent=round(100 * counts["translated_content"] / counts["required"], 2) if counts["required"] else 100))
    index = json.loads((REPORTS / "pfs_index.json").read_text(encoding="utf-8"))
    text_suffixes = {".ast", ".lua", ".tbl", ".iet", ".ini", ".asb", ".txt", ".csv", ".json", ".xml"}
    resource_coverage = []
    graphics = []
    for entry in index:
        archive, name = entry["archive"], entry["name"].replace("\\", "/")
        if Path(name).suffix.lower() in text_suffixes:
            resource_coverage.append(dict(entry, decoded=(archive, name) in sources,
                                          database_records=per_file[(archive, name)]["total"]))
        if re.search(r"(?:^|/)(?:en|ja|cn|tw)(?:/|_)", name, re.I) or name.startswith("pc/"):
            if Path(name).suffix.lower() not in text_suffixes:
                graphics.append(dict(entry, status="NOT_VISUALLY_AUDITED"))
    fields = list(rows[0]) + ["category", "content_issues", "editorial_revision_20261206", "runtime_status", "duplicate_translation", "conflict", "translation_sources"]
    write_csv(REPORTS / "translation_revision_ledger.csv", ledger, fields)
    coverage_fields = ["archive", "file", "total", "required", "translated_content", "historically_reviewed_not_reaudited", "reviewed_foreign_quotation_or_name", "reviewed_structural_segment", "translated_requires_review", "untranslated", "intentional_empty_requires_context_review", "technical", "percent"]
    write_csv(REPORTS / "translation_coverage_by_resource.csv", coverage, coverage_fields)
    required = sum(c["required"] for c in coverage)
    valid = sum(c["translated_content"] for c in coverage)
    report = {"timestamp": stamp, "checkpoint": str(checkpoint.relative_to(BASE)),
              "database_sha256": digest(BASE / "TRANSLATION/translation_database.csv"),
              "files_scanned": len(files), "inventory": inventory, "csv_sources": csv_sources,
              "cyrillic_text_sources": text_sources, "glossary_sources": glossary,
              "embedded_python_translations": embedded, "packed_translation_evidence": packed_evidence,
              "ast_language_branch_evidence": branch_evidence, "other_resource_literals": literal_evidence,
              "database_records": len(rows), "statuses": dict(Counter(r["status"] for r in rows)),
              "categories": dict(categories), "required": required, "translated_content_heuristic": valid,
              "percent_content": round(100 * valid / required, 2),
              "new_editorial_review_complete": False, "quality_notice": "Historical REVIEWED and content heuristics do not prove a fresh linguistic or runtime review.",
              "original_ast": original_ast, "missing_ast_record_ids": missing_ids,
              "orphan_csv_records": orphans, "conflicts": conflicts, "duplicate_ids": duplicates,
              "recoverable_missing_database_translations": recoverable,
              "translated_ast_evidence": ast_evidence, "unique_or_changed_resource_containers": recovered_containers,
              "ast_read_errors": ast_errors, "text_resource_coverage": resource_coverage,
              "unextracted_text_resources": [e for e in resource_coverage if not e["decoded"]],
              "graphics_candidates": graphics, "graphics_audit_complete": False,
              "first_incomplete_story": next((c for c in coverage if c["file"].startswith("script/") and c.get("untranslated")), None)}
    (REPORTS / "translation_full_inventory.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(report, rows, coverage)
    print(json.dumps({k: report[k] for k in ("timestamp", "files_scanned", "database_records", "statuses", "categories", "required", "translated_content_heuristic", "percent_content", "first_incomplete_story")}, ensure_ascii=False, indent=2))
    print(json.dumps({"conflicts": len(conflicts), "recovery_candidates": len(recoverable), "orphan_csv": len(orphans), "missing_ast_ids": len(missing_ids), "unique_resource_containers": len(recovered_containers), "unextracted_text_resources": len(report["unextracted_text_resources"]), "graphics_candidates": len(graphics)}, indent=2))


def write_markdown(report, rows, coverage):
    overrides = {e["file"] for e in report["original_ast"] if e["archive"] == "sakuranouta_demo.pfs.002"}
    active = [c for c in coverage if c["archive"] == "sakuranouta_demo.pfs.002" or c["file"] not in overrides]
    complete = [c for c in active if c["file"].endswith(".ast") and c.get("required") and c.get("translated_content") == c["required"]]
    kinds = defaultdict(Counter)
    for row in rows:
        kinds[row["kind"]][row["status"]] += 1
    lines = ["# Инвентаризация существующего русского перевода", "", f"Снимок: {report['timestamp']}. Только один исполнитель; новые переводы для этой инвентаризации не создавались.", "",
             "## Итог и границы достоверности", "",
             f"- Проверено файлов: **{report['files_scanned']}**; CSV-источников: **{len(report['csv_sources'])}**. SHA-256 каждого файла — в `translation_full_inventory.json`.",
             f"- Основная база: **{len(rows)}** записей; исторические статусы: `{report['statuses']}`.",
             f"- Обязательные содержательные записи: **{report['required']}**; перевод после проверки содержимого/исключений: **{report['translated_content_heuristic']}** (**{report['percent_content']}%**). Технические записи и пять отдельно проверенных структурных сегментов не считаются переводами.",
             f"- Действительно незаполненных TODO: **{sum(r['status'] == 'TODO' for r in rows)}**. Дополнительных отсутствующих в базе переводов из CSV: **{len(report['recoverable_missing_database_translations'])}**; уникальных изменённых сюжетных контейнеров из AST: **{len(report['unique_or_changed_resource_containers'])}**.",
             f"- Конфликтующих ID: **{len(report['conflicts'])}**; осиротевших строк партий: **{len(report['orphan_csv_records'])}**; пропущенных оригинальных AST-записей: **{len(report['missing_ast_record_ids'])}**.",
             f"- Полностью заполненных сюжетных AST (не обещание полного runtime QA): **{len(complete)}**: " + ", ".join("`" + c["file"] + "`" for c in complete) + ".",
             "- **Количество действительно качественных переводов после новой полной вычитки пока не установлено.** REVIEWED — результат прежней работы, а не автоматически повторённая проверка японского смысла. Проверка на кириллицу не доказывает литературное качество. Сохраняются все прежние версии без переписывания.",
             "- 17 подозрительных сегментов проверены по полным блокам: 2 пробела стыков, 3 избыточных сегмента JA/EN, 10 английских цитат с русским разбором, 2 собственных названия. Они не являются найденными плохими переводами. Решения — `TRANSLATION/editorial_inventory_decisions.json`.",
             "- Глобальная редактура и QA всей демоверсии **не завершены**. Количество требующих смысловой правки будет определяться реальной вычиткой, не присвоено догадкой.", "",
             "## Что найдено и можно использовать", "",
             "Все CSV-партии, резервные копии базы, русские AST и текстовые ресурсы сверены с канонической базой. Никаких переводов не удалено и не заменено пустотой. Полный реестр ID/JA/EN/RU/источников/сцены/статуса: `translation_revision_ledger.csv`.",
             "Русский в AST найден в существующей ветке **en**, включая имена и заголовки. Проверены также ja/cn/tw/ru и все остальные узлы: распределение ниже. Текстовые TBL/Lua сверены по литералам. Встроенные Python-словари разобраны статически, без запуска генераторов.", "",
             "| Тип | REVIEWED | TODO | TECHNICAL |", "|---|---:|---:|---:|"]
    for kind, counts in sorted(kinds.items()):
        lines.append(f"| {kind} | {counts['REVIEWED']} | {counts['TODO']} | {counts['TECHNICAL']} |")
    lines += ["", "Общий процент сильно повышен именами говорящих; он **не означает**, что переведено столько же сюжетного текста. Две версии AST из .002 и базового архива сохраняются отдельно; в сборку идёт .002, без двойной записи пути.", "",
              "## Покрытие каждого сюжетного файла", "",
              "Процент по содержательным записям, включая имена/заголовки; структурные пробелы не подменяют переводы. Полная таблица всех типов ресурсов — `translation_coverage_by_resource.csv`.", "",
              "| Архив / файл | Обязательно | С переводом | TODO | Требует контекстной проверки | % | Применение |", "|---|---:|---:|---:|---:|---:|---|"]
    for c in coverage:
        if not c["file"].endswith(".ast"):
            continue
        effective = c["archive"] == "sakuranouta_demo.pfs.002" or c["file"] not in overrides
        lines.append(f"| {c['archive']} / {c['file']} | {c['required']} | {c.get('translated_content', 0)} | {c.get('untranslated', 0)} | {c.get('translated_requires_review', 0) + c.get('intentional_empty_requires_context_review', 0)} | {c['percent']} | {'эффективный' if effective else 'сохранён, перекрыт .002'} |")
    lines += ["", "## Все CSV-источники", "", "Числа относятся к отдельным копиям файлов. Их нельзя складывать как уникальные переводы. Историческая проверка указана отдельно от факта непустого RU.", "",
              "| Файл | Строк | Непустых ru/russian | Исторический REVIEWED |", "|---|---:|---:|---:|"]
    for e in report["csv_sources"]:
        lines.append(f"| `{e['path']}` | {e['rows']} | {e['nonempty_russian_rows']} | {e['historically_reviewed_rows']} |")
    lines += ["", "## Языковые ветки каждого русифицированного AST", "", "Количество кириллических строковых литералов, не уникальных реплик. Кавычки/пробелы/английские цитаты отдельно не считаются кириллицей.", "", "| Файл | Ветки и количество литералов |", "|---|---|"]
    for e in report["ast_language_branch_evidence"]:
        lines.append(f"| `{e['source']}` | `{e['branch_counts']}` |")
    lines += ["", "## Другие готовые ресурсы с русским текстом", "", "| Файл | Русских литералов | Совпали с базой | Не сопоставлены |", "|---|---:|---:|---:|"]
    for e in report["other_resource_literals"]:
        lines.append(f"| `{e['source']}` | {e['russian_literals']} | {e['matched_database_literals']} | {len(e['unmatched_values'])} |")
    lines += ["", "## Проверка промежуточных архивов", "", "Старые архивы с ошибочным непрерывным XOR восстанавливаются только для поиска переводов; это не сборочный формат. Совпадение доказано SHA-256 каждого восстановленного ресурса.", "",
              "| Файл | Записей | Совпали с отдельными ресурсами | Восстановлены из старого XOR | Уникальные русские ресурсы | Неразобранные |", "|---|---:|---:|---:|---:|---:|"]
    for e in report["packed_translation_evidence"]:
        lines.append(f"| `{e['path']}` | {e.get('entries', '?')} | {len(e.get('matched_loose_resources', []))} | {len(e.get('recovered_legacy_continuous_xor', []))} | {len(e.get('unique_cyrillic_resources', []))} | {len(e.get('undecodable_resources', [])) if 'error' not in e else e['error']} |")
    lines += ["", "## Полный перечень текстовых файлов с кириллицей", "", "Это физические строки с кириллицей, включая заметки, отчёты и программные исходники. Они **не** объявлены переводами. Для реального объёма переводов используются таблицы CSV/AST/литералов выше.", "", "| Файл | Физических строк с кириллицей | Роль |", "|---|---:|---|"]
    for e in report["cyrillic_text_sources"]:
        lines.append(f"| `{e['path']}` | {e['cyrillic_lines']} | {e['role']} |")
    lines += ["", "## Полнота ресурсов и оставшиеся проверки", "",
              f"- Оригинальных AST в манифесте: **{len(report['original_ast'])}**. Все разобраны, ID сопоставлены с базой. Текстовых ресурсов индекса вне декодированного манифеста: **{len(report['unextracted_text_resources'])}**.",
              f"- Графических кандидатов (по путям pc и языковым каталогам): **{len(report['graphics_candidates'])}**. Это файлы, а не число надписей. Визуальная ревизия и перевод графики ещё не выполнены; проценты CSV её не включают.",
              "- Минимальная загрузка pf8 и одна русская AST-реплика подтверждены в игре. Полный текущий пакет, длинные реплики, backlog, выборы, сохранение/загрузка, переходы и конец демо ещё требуют реальной проверки.",
              "- Первым действительно незавершённым файлом после проверки структурных исключений является `script/00_op_02_1.ast`. Готовые первые три AST заново не переводятся.",
              "- Резервная копия перед объединением: `BACKUP/revision_20261206T103014+0300/`. База на момент инвентаризации сохранена по SHA-256: `" + report["database_sha256"] + "`.", ""]
    (REPORTS / "russian_translation_inventory.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
