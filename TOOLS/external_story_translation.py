"""Export missing effective story text; validate/import external CSV without building.

Editable CSVs are never trusted as source data. Immutable templates, a complete
DB snapshot, original AST hashes and stable IDs are checked before any import.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import hashlib
import io
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from build_translation_patch import translate_ast
from extract_translation import iter_strings, record_id

BASE = Path(__file__).resolve().parents[1]
COLUMNS = ("file", "id", "ja", "en", "ru", "context", "status")
KINDS = {"ast_text", "ast_select"}
ACTIVE = {"REVIEWED", "TESTED"}
STRUCTURAL = {"formatting_segment", "surplus_language_segment"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        rows = list(reader)
    if not fields or len(fields) != len(set(fields)) or any(None in r or any(v is None for v in r.values()) for r in rows):
        raise ValueError(f"Malformed CSV: {path}")
    return fields, rows


def csv_bytes(fields, rows, encoding="utf-8-sig"):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode(encoding)


def write_new(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def inside(root, value):
    path = (root / value).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Path outside export: {value}")
    return path


def group_key(row):
    return row["archive"], row["file"], row["block"], row["location"].rsplit("[", 1)[0]


def identify(rows):
    by_id = {}
    for row in rows:
        if row["id"] in by_id:
            raise ValueError(f"Duplicate database ID: {row['id']}")
        if row["id"] != record_id(*(row[k] for k in ("archive", "file", "kind", "block", "location"))):
            raise ValueError(f"Unstable identity: {row['id']}")
        by_id[row["id"]] = row
    return by_id


def select_missing(rows, decisions):
    latest = {}
    for row in rows:
        if row["file"].endswith(".ast"):
            latest[row["file"]] = max(latest.get(row["file"], ""), row["archive"])
    missing, excluded = [], Counter()
    pending_review = []
    for row in rows:
        if row["kind"] not in KINDS:
            excluded["not_story_text"] += 1
        elif row["archive"] != latest[row["file"]]:
            excluded["superseded_original_version"] += 1
        elif row["status"] == "TECHNICAL" or row["notes"].startswith("EMPTY_LITERAL:") or decisions.get(row["id"], {}).get("classification") in STRUCTURAL:
            excluded["technical_or_intentional"] += 1
        elif row["ru"].strip():
            excluded["existing_russian_preserved"] += 1
            if row["status"] not in ACTIVE:
                pending_review.append(row["id"])
        else:
            if row["status"] != "TODO":
                raise ValueError(f"Empty non-TODO record requires investigation: {row['id']}")
            missing.append(row)
    return missing, dict(excluded), pending_review


def split_batches(rows, target=400):
    # Keep every language container intact, including both options of a choice.
    units = []
    seen = set()
    for row in rows:
        key = group_key(row)
        if units and group_key(units[-1][0]) == key:
            units[-1].append(row)
        else:
            if key in seen:
                raise ValueError("Noncontiguous story group in database")
            seen.add(key)
            units.append([row])
    if not rows:
        return []
    count = max(1, math.ceil(len(rows) / target))
    batches, position, remaining = [], 0, len(rows)
    for number in range(count):
        slots = count - number
        ideal = remaining / slots
        batch = []
        while position < len(units):
            unit = units[position]
            if batch and slots > 1 and len(batch) >= 300 and abs(len(batch) - ideal) <= abs(len(batch) + len(unit) - ideal):
                break
            batch.extend(unit)
            position += 1
        if len(rows) >= 300 and not 300 <= len(batch) <= 500:
            raise ValueError(f"Cannot split intact groups into 300–500 records: {len(batch)}")
        batches.append(batch)
        remaining -= len(batch)
    if position != len(units) or remaining:
        raise ValueError("Export partition lost records")
    return batches


def export_all(base=BASE):
    root = base / "EXTERNAL_TRANSLATION"
    if root.exists():
        raise ValueError("Export directory already exists; do not overwrite returned translations")
    database = base / "TRANSLATION/translation_database.csv"
    original = database.read_bytes()
    fields, rows = read_csv(database)
    identify(rows)
    decisions_path = base / "TRANSLATION/editorial_inventory_decisions.json"
    decisions = json.loads(decisions_path.read_text(encoding="utf-8"))["decisions"]
    missing, excluded, pending = select_missing(rows, decisions)
    sources_path = base / "REPORTS/decoded_resources_manifest.json"
    sources = {(e["archive"], e["name"].replace("\\", "/")): e for e in json.loads(sources_path.read_text(encoding="utf-8"))}
    source_records = []
    for key in sorted({(r["archive"], r["file"]) for r in missing}):
        entry = sources[key]
        if digest((base / entry["output"]).read_bytes()) != entry["decoded_sha256"]:
            raise ValueError(f"Original AST changed: {key}")
        source_records.append({"archive": key[0], "file": key[1], "path": entry["output"], "sha256": entry["decoded_sha256"]})
    groups, order, speakers = {}, defaultdict(list), defaultdict(list)
    for row in rows:
        if row["kind"] in KINDS:
            key = group_key(row)
            if key not in groups:
                groups[key] = []
                order[key[:2]].append(key)
            groups[key].append(row)
        elif row["kind"] == "speaker":
            speakers[(row["archive"], row["file"], row["block"])].append(row["ru"] or row["ja"] or row["en"])
    neighbors = {}
    for keys in order.values():
        for n, key in enumerate(keys):
            neighbors[key] = keys[max(0, n - 1):n + 2]

    def context(row):
        key = group_key(row)
        items = groups[key]
        en_parts = [r["en"] for r in items]
        value = {"archive": row["archive"], "block": row["block"], "kind": row["kind"], "location": row["location"],
                 "speaker": speakers[key[:3]], "segment": items.index(row) + 1, "segments_in_group": len(items),
                 "alignment": row["alignment"], "group_ids": [r["id"] for r in items],
                 "ja_complete": row.get("ja_block", ""), "en_complete": row.get("en_block", "") or "\n".join(en_parts),
                 "warning": "Переводить полный блок по JA; индексы JA/EN могут не совпадать по смыслу. В ru этой строки — только её часть, без повторения всего блока.",
                 "neighbors": []}
        for neighbor in neighbors[key]:
            if neighbor == key:
                continue
            group = groups[neighbor]
            value["neighbors"].append({"position": "before" if neighbors[key].index(neighbor) < neighbors[key].index(key) else "after",
                                       "block": neighbor[2], "speaker": speakers[neighbor[:3]],
                                       "ja": group[0].get("ja_block", ""), "en": group[0].get("en_block", ""),
                                       "ru": "".join(r["ru"] for r in group)})
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    batches = split_batches(missing)
    manifest = {"schema": 1, "created": dt.datetime.now().astimezone().isoformat(), "columns": COLUMNS,
                "scope": "Missing effective AST dialogue, narration, monologues and choices; original database relative order",
                "database_snapshot": "ORIGINALS/translation_database.csv", "database_sha256": digest(original),
                "decisions": "ORIGINALS/editorial_inventory_decisions.json", "decisions_sha256": digest(decisions_path.read_bytes()),
                "required_records": len(missing), "files": len({r["file"] for r in missing}), "excluded": excluded,
                "existing_russian_requiring_review_ids": pending, "source_asts": source_records, "batches": []}
    protected = [database, base / "PROGRESS.md", base / "PATCH/sakuranouta_demo.pfs.003"]
    before = {str(p.relative_to(base)): digest(p.read_bytes()) for p in protected if p.exists()}
    write_new(root / manifest["database_snapshot"], original)
    write_new(root / manifest["decisions"], decisions_path.read_bytes())
    write_new(root / "ORIGINALS/glossary.csv", (base / "TRANSLATION/glossary.csv").read_bytes())
    for number, batch in enumerate(batches, 1):
        name = f"batch_{number:03d}.csv"
        exported = [{k: row[k] for k in COLUMNS if k != "context"} | {"context": context(row)} for row in batch]
        data = csv_bytes(COLUMNS, exported)
        editable, template = f"BATCHES/{name}", f"ORIGINALS/{name}"
        write_new(root / editable, data)
        write_new(root / template, data)
        manifest["batches"].append({"name": name, "editable": editable, "template": template, "template_sha256": digest(data),
                                    "records": len(batch), "ids": [r["id"] for r in batch],
                                    "first_file": batch[0]["file"], "last_file": batch[-1]["file"]})
    after = {str(p.relative_to(base)): digest(p.read_bytes()) for p in protected if p.exists()}
    if before != after:
        raise ValueError("Working database, progress or package changed during export")
    manifest["protected_files_unchanged"] = before
    manifest_data = json_bytes(manifest)
    write_new(root / "manifest.json", manifest_data)
    write_new(root / "manifest.sha256", (digest(manifest_data) + "\n").encode("ascii"))
    print(json.dumps({"export": str(root), "records": len(missing), "files": manifest["files"],
                      "batches": [b["records"] for b in manifest["batches"]], "protected_files_unchanged": True}, ensure_ascii=False, indent=2))
    return manifest


def check_import(root, batch_path, database, base=BASE, reviewed=False):
    manifest_data = (root / "manifest.json").read_bytes()
    if digest(manifest_data) != (root / "manifest.sha256").read_text(encoding="ascii").strip():
        raise ValueError("Export manifest hash mismatch")
    manifest = json.loads(manifest_data.decode("utf-8"))
    if manifest["schema"] != 1 or tuple(manifest["columns"]) != COLUMNS:
        raise ValueError("Unsupported export schema")
    matches = [b for b in manifest["batches"] if b["name"] == batch_path.name]
    if len(matches) != 1:
        raise ValueError("Unknown batch filename; retain batch_NNN.csv")
    batch = matches[0]
    template_path = inside(root, batch["template"])
    if digest(template_path.read_bytes()) != batch["template_sha256"]:
        raise ValueError("Original template hash mismatch")
    snapshot_path = inside(root, manifest["database_snapshot"])
    if digest(snapshot_path.read_bytes()) != manifest["database_sha256"]:
        raise ValueError("Original database snapshot hash mismatch")
    original_fields, original_rows = read_csv(snapshot_path)
    original = identify(original_rows)
    decisions_path = inside(root, manifest["decisions"])
    if digest(decisions_path.read_bytes()) != manifest["decisions_sha256"]:
        raise ValueError("Editorial decisions snapshot hash mismatch")
    decisions = json.loads(decisions_path.read_text(encoding="utf-8"))["decisions"]
    eligible, _, _ = select_missing(original_rows, decisions)
    eligible_ids = {r["id"] for r in eligible}
    fields, current_rows = read_csv(database)
    current = identify(current_rows)
    if fields != original_fields or [r["id"] for r in current_rows] != [r["id"] for r in original_rows]:
        raise ValueError("Database schema or record order/identities changed")
    for row in current_rows:
        if any(row[k] != original[row["id"]][k] for k in fields if k not in {"ru", "status", "notes"}):
            raise ValueError(f"Database source field changed: {row['id']}")
    template_fields, expected = read_csv(template_path)
    incoming_fields, incoming = read_csv(batch_path)
    if tuple(incoming_fields) != COLUMNS or template_fields != incoming_fields:
        raise ValueError("CSV columns changed")
    expected_ids = batch["ids"]
    if len(expected_ids) != len(set(expected_ids)) or len(expected_ids) != batch["records"] or [r["id"] for r in expected] != expected_ids:
        raise ValueError("Invalid original batch identity list")
    if [r["id"] for r in incoming] != expected_ids:
        raise ValueError("Missing, duplicate, reordered or unexpected batch IDs")
    proposed = copy.deepcopy(current_rows)
    targets = {r["id"]: r for r in proposed}
    new, unchanged = [], []
    for result, source in zip(incoming, expected):
        for k in COLUMNS:
            if k != "ru" and result[k] != source[k]:
                raise ValueError(f"Source column changed: {source['id']}:{k}")
        if source["id"] not in eligible_ids or any(source[k] != original[source["id"]][k] for k in ("file", "ja", "en", "ru", "status")):
            raise ValueError("Template does not match an eligible original story record")
        ru = result["ru"]
        # `__EMPTY__` marks an intentionally empty trailing segment whose JA and EN are both
        # empty and whose meaning is carried by another segment of the same group (EN literal
        # folded into the first segment). Mirrors apply_story_batches.py; stored as empty ru
        # with an EMPTY_LITERAL: note so the builder still treats the group as complete.
        intentionally_empty = ru.strip() == "__EMPTY__"
        if intentionally_empty:
            if source["ja"].strip() or source["en"].strip():
                raise ValueError(f"__EMPTY__ sentinel used on a non-empty source segment: {source['id']}")
            ru = ""
        elif not ru.strip() or "�" in ru or "\x00" in ru or re.fullmatch(r"\s*(?:TODO|TBD|тест|заглушка)\s*", ru, re.I):
            raise ValueError(f"Missing or invalid Russian: {source['id']}")
        if not intentionally_empty:
            if any(ord(c) < 32 and c not in "\n\r\t" for c in ru):
                raise ValueError(f"Control character in translation: {source['id']}")
            if re.search(r"[぀-ヿ㐀-鿿]", ru):
                raise ValueError(f"Untranslated Japanese in Russian field: {source['id']}")
            # Pure-punctuation segments (ellipsis/dots/middle-dots) have no real letters to
            # require Cyrillic for; mirrors apply_story_batches.py where `……` → `…`.
            substantive_source = re.sub(r"[\s・…。、｡!?！？.\-—…「」『』]", "", source["ja"] or source["en"])
            if substantive_source and not re.search(r"[А-Яа-яЁё]", ru):
                raise ValueError(f"No Cyrillic in substantive Russian translation: {source['id']}")
        row = targets[source["id"]]
        old = original[source["id"]]
        if old["ru"].strip() or old["status"] != "TODO" or old["kind"] not in KINDS:
            raise ValueError("Export attempted to include an existing translation or non-story record")
        if row["ru"]:
            if row["ru"] != ru or row["status"] not in ACTIVE | {"DRAFT"}:
                raise ValueError(f"Would overwrite existing translation: {source['id']}")
            if row["status"] in ACTIVE or not reviewed:
                unchanged.append(row["id"])
                continue
        elif row["status"] != "TODO":
            raise ValueError(f"Unexpected current record state: {row['id']}")
        row["ru"] = ru
        row["status"] = "REVIEWED" if reviewed else "DRAFT"
        note = ("EMPTY_LITERAL: JA и EN пусты; смысл полностью покрыт другим сегментом группы. " if intentionally_empty else "") + f"EXTERNAL_IMPORT: {batch['name']}; literary review " + ("explicitly confirmed" if reviewed else "pending")
        row["notes"] = (row["notes"] + " | " if row["notes"] else "") + note
        new.append(row["id"])
    touched = {(original[r["id"]]["archive"], r["file"]) for r in incoming}
    ast_checks = []
    for archive, file in sorted(touched):
        source = next(s for s in manifest["source_asts"] if (s["archive"], s["file"]) == (archive, file))
        source_path = (base / source["path"]).resolve()
        if not source_path.is_relative_to((base / "EXTRACTED/decoded").resolve()):
            raise ValueError("Original AST outside decoded sources")
        data = source_path.read_bytes()
        if digest(data) != source["sha256"]:
            raise ValueError(f"Original AST hash changed: {file}")
        local = copy.deepcopy([r for r in proposed if (r["archive"], r["file"]) == (archive, file)])
        # DRAFT is promoted only in this temporary AST simulation, never in DB.
        for row in local:
            if row["status"] == "DRAFT" and row["ru"]:
                row["status"] = "REVIEWED"
        selected = [r for r in local if r["status"] in ACTIVE and r["ru"] and r["kind"] in KINDS | {"speaker", "savetitle"}]
        text = data.decode("utf-8")
        translated, stats = translate_ast(archive, file, text, local, selected)
        if translated is not None:
            def skeleton(value):
                parts, end = [], 0
                for node in iter_strings(value):
                    parts.extend((value[end:node.start], "<STRING>"))
                    end = node.end
                return "".join(parts) + value[end:]
            if skeleton(text) != skeleton(translated):
                raise ValueError(f"Non-string AST data changed: {file}")
        ast_checks.append({"file": file, "original_sha256": source["sha256"], "japanese_and_nonstring_data_unchanged": True, "statistics": dict(stats)})
    result = {"status": "PASS_STRUCTURAL_NOT_LITERARY_OR_RUNTIME", "batch": batch["name"],
              "input_sha256": digest(batch_path.read_bytes()), "database_before_sha256": digest(database.read_bytes()),
              "records": len(incoming), "new_or_promoted_records": len(new), "already_identical": len(unchanged),
              "import_status": "REVIEWED" if reviewed else "DRAFT", "new_ids": new, "ast_checks": ast_checks}
    return result, fields, proposed


def import_batch(root, batch, database, base=BASE, apply=False, reviewed=False, progress=None):
    report, fields, proposed = check_import(root, batch, database, base, reviewed)
    if apply and report["new_ids"]:
        if progress is None:
            progress = base / "PROGRESS.md"
        old_progress = progress.read_bytes()
        before = database.read_bytes()
        stamp = dt.datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%f%z")
        backup = root / "IMPORT_BACKUPS" / (stamp + "_" + batch.stem)
        write_new(backup / "translation_database.csv", before)
        write_new(backup / "PROGRESS.md", old_progress)
        write_new(backup / "returned_batch.csv", batch.read_bytes())
        if digest(database.read_bytes()) != report["database_before_sha256"] or digest(batch.read_bytes()) != report["input_sha256"] or progress.read_bytes() != old_progress:
            raise ValueError("Inputs changed during validation; nothing applied")
        # Existing consumers read the canonical database as plain UTF-8.
        data = csv_bytes(fields, proposed, encoding="utf-8")
        section = (f"\n## Внешняя партия {batch.name} — {stamp}\n\n"
                   f"- Импортировано/повышено записей: {report['new_or_promoted_records']}; статус `{report['import_status']}`. Существующие отличающиеся переводы не перезаписаны.\n"
                   "- ID, порядок, исходные поля и полные AST-группы проверены. Японский текст и управляющая структура не изменены.\n"
                   f"- Резервная копия: `{backup.relative_to(base)}`.\n"
                   "- Сборка и установленный патч не менялись. Литературная проверка не подразумевается структурной; runtime не проверен.\n")
        text = old_progress.decode("utf-8")
        title, _, rest = text.partition("\n")
        new_progress = (title + "\n" + section + rest).encode("utf-8")
        db_temp = database.with_name(database.name + ".external-importing")
        progress_temp = progress.with_name(progress.name + ".external-importing")
        write_new(db_temp, data)
        write_new(progress_temp, new_progress)
        try:
            db_temp.replace(database)
            progress_temp.replace(progress)
        except OSError:
            database.write_bytes(before)
            progress.write_bytes(old_progress)
            raise
        report["backup"] = str(backup.relative_to(base))
        report["database_after_sha256"] = digest(database.read_bytes())
        report["applied"] = True
        write_new(root / "IMPORT_REPORTS" / (stamp + "_" + batch.stem + ".json"), json_bytes(report))
    else:
        report["applied"] = False
    print(json.dumps({k: v for k, v in report.items() if k not in {"new_ids", "ast_checks"}}, ensure_ascii=False, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("export")
    importer = sub.add_parser("import")
    importer.add_argument("batch", type=Path)
    importer.add_argument("--apply", action="store_true", help="Apply validated CSV, back up DB and update PROGRESS; default dry-run")
    importer.add_argument("--reviewed", action="store_true", help="Explicit assertion that the whole returned batch passed literary review; otherwise import as DRAFT")
    args = parser.parse_args()
    if args.command == "export":
        export_all()
    else:
        report = import_batch(BASE / "EXTERNAL_TRANSLATION", args.batch.resolve(), BASE / "TRANSLATION/translation_database.csv", apply=args.apply, reviewed=args.reviewed)
        if report["applied"]:
            from audit_story_completion import refresh
            refresh()


if __name__ == "__main__":
    main()
