"""Audit every original scenario index and maintain story-only completion counts.

No database writes, archive changes, UI work, installation or game interaction.
A translated file is not automatically marked as tested in the game.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from extract_translation import extract_ast
from list_pfs import ROOT, read_archive

BASE = Path(__file__).resolve().parents[1]
KINDS = {"ast_text", "ast_select"}
ACTIVE = {"REVIEWED", "TESTED"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def refresh(audit=False):
    database = BASE / "TRANSLATION/translation_database.csv"
    with database.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    manifests = json.loads((BASE / "REPORTS/decoded_resources_manifest.json").read_text(encoding="utf-8"))
    scenarios = {(m["archive"], m["name"].replace("\\", "/")): m for m in manifests if m["name"].endswith(".ast")}
    decisions = json.loads((BASE / "TRANSLATION/editorial_inventory_decisions.json").read_text(encoding="utf-8"))["decisions"]
    structural = {k for k, v in decisions.items() if v["classification"] in {"formatting_segment", "surplus_language_segment"}}
    by_source = defaultdict(list)
    for row in rows:
        if row["file"].endswith(".ast"):
            by_source[(row["archive"], row["file"])].append(row)
    if set(by_source) - set(scenarios):
        raise ValueError("Database scenario absent from original decoded manifest")
    audit_result = None
    if audit:
        catalog = []
        for archive in sorted(ROOT.glob("*.pfs*")):
            if archive.name == "sakuranouta_demo.pfs.003":
                continue
            entries, _, magic = read_archive(archive)
            catalog.extend({"archive": archive.name, "name": e["name"].replace("\\", "/"), "format": magic.decode("ascii")} for e in entries)
        indexed = {(e["archive"], e["name"]) for e in catalog if e["name"].endswith(".ast")}
        if indexed != set(scenarios):
            raise ValueError(f"Unaccounted AST resources: {indexed ^ set(scenarios)}")
        identities = set()
        for key, manifest in sorted(scenarios.items()):
            source = BASE / manifest["output"]
            if sha(source) != manifest["decoded_sha256"]:
                raise ValueError(f"Decoded original changed: {key}")
            extracted, _, _ = extract_ast(*key, source.read_bytes().decode("utf-8"))
            existing = {r["id"]: r for r in by_source[key]}
            if set(existing) != {r["id"] for r in extracted}:
                raise ValueError(f"Missing or surplus scenario identities: {key}")
            for record in extracted:
                if record["id"] in identities:
                    raise ValueError("Duplicate scenario ID")
                identities.add(record["id"])
                for field in ("archive", "file", "kind", "block", "location", "ja", "en", "cn", "tw", "char_offset", "char_length"):
                    if str(record[field]) != existing[record["id"]][field]:
                        raise ValueError(f"Source/ID mismatch: {key}:{record['id']}:{field}")
        loose = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*.ast")]
        non_ast = [e for e in catalog if e["name"].startswith("script/") and not e["name"].endswith(".ast")]
        audit_result = {"status": "PASS_ALL_ORIGINAL_AST_IDENTITIES", "original_archive_entries": len(catalog),
                        "ast_archive_resources": len(indexed), "checked_database_records": len(identities),
                        "other_script_resources": non_ast, "loose_ast_files": loose,
                        "database_sha256": sha(database), "runtime_qa": "NOT_PERFORMED_BY_AUDIT"}
        if loose or non_ast:
            audit_result["status"] = "REQUIRES_ADDITIONAL_RESOURCE_REVIEW"
        (BASE / "REPORTS/story_source_audit.json").write_text(json.dumps(audit_result, ensure_ascii=False, indent=2), encoding="utf-8")
    effective = {}
    for key in sorted(scenarios):
        if key[1] not in effective or key[0] > effective[key[1]][0]:
            effective[key[1]] = key
    files = []
    totals = Counter()
    for file, key in sorted(effective.items()):
        local = by_source[key]
        required = [r for r in local if r["kind"] in KINDS and r["status"] != "TECHNICAL" and r["id"] not in structural]
        if not required:
            continue
        translated = [r for r in required if r["status"] in ACTIVE and r["ru"].strip()]
        missing = [r for r in required if r not in translated]
        groups = defaultdict(list)
        for row in required:
            groups[(row["block"], row["location"].rsplit("[", 1)[0])].append(row)
        complete_groups = sum(all(r["status"] in ACTIVE and r["ru"].strip() for r in group) for group in groups.values())
        complete = not missing
        status = "Полностью переведён" if complete else "Частично переведён" if translated else "Есть непереведённые реплики"
        item = {"archive": key[0], "file": file, "status": status, "required_segments": len(required),
                "translated_segments": len(translated), "remaining_segments": len(missing),
                "text_groups": len(groups), "complete_text_groups": complete_groups,
                "percent": round(100 * len(translated) / len(required), 2),
                "editorial_status": "Требует полной проверки прежнего перевода", "runtime_status": "Не проверен целиком в игре"}
        files.append(item)
        totals.update({"required_segments": len(required), "translated_segments": len(translated), "remaining_segments": len(missing),
                       "text_groups": len(groups), "complete_text_groups": complete_groups, "files": 1, "complete_files": int(complete)})
    result = {"database_sha256": sha(database), "scope": "All effective original AST dialogue, narration and choice text; names and save titles excluded from translation percentage",
              "statistics": dict(totals), "files": files}
    (BASE / "REPORTS/story_completion.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    with (BASE / "REPORTS/story_file_status.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=tuple(files[0]))
        writer.writeheader()
        writer.writerows(files)
    text = ["# Сюжет: фактический охват перевода", "", "Процент считается по текстовым сегментам, без имён персонажей и интерфейса.",
            "Группа — одна исходная реплика/повествовательный блок или контейнер вариантов выбора; она может включать несколько сегментов.",
            "Отсутствие пропусков не означает полной литературной вычитки или проверки файла в игре.", "",
            f"Сегменты: {totals['translated_segments']} переведено / {totals['required_segments']} всего; осталось {totals['remaining_segments']}.",
            f"Полные текстовые группы: {totals['complete_text_groups']} / {totals['text_groups']}. Файлы без пропусков: {totals['complete_files']} / {totals['files']}.", "",
            "| Файл | Статус | Переведено сегментов | Осталось | Проверка в игре |", "|---|---|---:|---:|---|"]
    text.extend(f"| `{r['file']}` | {r['status']} | {r['translated_segments']} / {r['required_segments']} | {r['remaining_segments']} | {r['runtime_status']} |" for r in files)
    (BASE / "STORY_STATUS.md").write_text("\n".join(text) + "\n", encoding="utf-8")
    print(json.dumps({"statistics": dict(totals), "audit": audit_result}, ensure_ascii=False, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit", action="store_true")
    refresh(parser.parse_args().audit)
