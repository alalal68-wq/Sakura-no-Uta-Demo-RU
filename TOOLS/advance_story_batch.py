"""Apply a validated new batch, back up, prove preservation, build and verify pf8.

Does not install packages or interact with a running game. Runtime QA remains
explicitly pending until the game can safely be restarted with the new package.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import datetime as dt
import hashlib
import io
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import apply_story_batches
from audit_story_completion import refresh as refresh_story_completion
import build_translation_patch
import verify_translation_patch

BASE = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def records(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def coverage(rows):
    decisions = json.loads((BASE / "TRANSLATION/editorial_inventory_decisions.json").read_text(encoding="utf-8"))["decisions"]
    structural = {k for k, v in decisions.items() if v["classification"] in {"formatting_segment", "surplus_language_segment"}}
    grouped = defaultdict(Counter)
    for r in rows:
        c = grouped[(r["archive"], r["file"])]
        c["total"] += 1
        c[r["status"]] += 1
        if r["status"] != "TECHNICAL" and r["id"] not in structural:
            c["required"] += 1
            if r["ru"].strip() and r["status"] in {"REVIEWED", "TESTED"}:
                c["translated"] += 1
    result = [{"archive": a, "file": f, **dict(c), "percent": round(100 * c["translated"] / c["required"], 2) if c["required"] else 100}
              for (a, f), c in sorted(grouped.items())]
    fields = ("archive", "file", "total", "required", "translated", "REVIEWED", "TESTED", "TODO", "TECHNICAL", "percent")
    with (BASE / "REPORTS/translation_current_coverage.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("batch", type=Path)
    args = parser.parse_args()
    batch = args.batch.resolve()
    database = BASE / "TRANSLATION/translation_database.csv"
    validation_path = BASE / "REPORTS" / (batch.stem + "_validation.json")
    validation = json.loads(validation_path.read_text(encoding="utf-8"))
    if validation["status"] != "PASS_STRUCTURAL_NOT_RUNTIME" or validation["database_before_sha256"] != sha(database) or validation["batch_sha256"] != sha(batch):
        raise ValueError("Batch/database changed since validation")
    before = records(database)
    stamp = dt.datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%z")
    checkpoint = BASE / "BACKUP" / (stamp + "_" + batch.stem + ".zip")
    backup_paths = [database, BASE / "TRANSLATION/glossary.csv", batch,
                    BASE / "REPORTS/translation_patch_build.json", BASE / "REPORTS/translation_patch_verification.json"]
    manifest = [{"path": str(p.relative_to(BASE)), "sha256": sha(p)} for p in backup_paths]
    with zipfile.ZipFile(checkpoint, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in backup_paths:
            archive.write(path, str(path.relative_to(BASE)))
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    with contextlib.redirect_stdout(io.StringIO()):
        apply_story_batches.main()
    after = records(database)
    original = {r["id"]: r for r in before}
    if len(original) != len(after) or set(original) != {r["id"] for r in after}:
        raise ValueError("Database identities changed")
    changed = [r for r in after if r != original[r["id"]]]
    if {r["id"] for r in changed} != set(validation["newly_translated_ids"]):
        raise ValueError("Unexpected changed records")
    for row in changed:
        old = original[row["id"]]
        if old["status"] != "TODO" or old["ru"]:
            raise ValueError("Existing translation modified")
        if any(row[k] != old[k] for k in row if k not in {"ru", "status", "notes"}):
            raise ValueError("Source fields modified")
    build_translation_patch.main()
    verify_translation_patch.main()
    build = json.loads((BASE / "REPORTS/translation_patch_build.json").read_text(encoding="utf-8"))
    counts = dict(Counter(r["status"] for r in after))
    per_file = coverage(after)
    story = refresh_story_completion()
    result = {"status": "PASS_OFFLINE", "timestamp": stamp, "checkpoint": str(checkpoint.relative_to(BASE)),
              "story_statistics": story["statistics"],
              "new_records": len(changed), "existing_translations_changed": 0, "source_fields_changed": 0,
              "database_sha256": sha(database), "statuses": counts, "package_sha256": build["package_sha256"],
              "runtime_status": "PENDING_NEW_REVISION_NOT_INSTALLED", "batch": str(batch.relative_to(BASE))}
    (BASE / "REPORTS" / (batch.stem + "_checkpoint.json")).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    progress = BASE / "PROGRESS.md"
    old_progress = progress.read_text(encoding="utf-8")
    section = (f"\n## {batch.stem} — {stamp}\n\n"
               f"- Добавлено только {len(changed)} отсутствовавших записей; прежние переводы и исходные поля не изменены.\n"
               f"- База: {counts}; SHA-256 `{result['database_sha256']}`.\n"
               f"- pf8: `{build['package_sha256']}`, {build['package_size']} байт; независимая проверка PASS.\n"
               f"- Копия до применения: `{result['checkpoint']}`. Отчёт: `REPORTS/{batch.stem}_checkpoint.json`.\n"
               "- Runtime новой ревизии ещё не проверен: установленный архив открытой игры не заменялся. Рабочее доказательство предыдущей ревизии сохранено отдельно.\n"
               f"- Только сюжет (без имён и интерфейса): {story['statistics']['translated_segments']} / {story['statistics']['required_segments']} сегментов; осталось {story['statistics']['remaining_segments']}. Реестр: `STORY_STATUS.md`.\n"
               "- Текущее покрытие всех ресурсов: `REPORTS/translation_current_coverage.csv`. Инвентаризация существовавших до новых партий переводов — датированный снимок, не текущая статистика.\n")
    title, _, rest = old_progress.partition("\n")
    progress.write_text(title + "\n" + section + rest, encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    incomplete = [r for r in story["files"] if r["remaining_segments"]]
    print("Next incomplete story:", incomplete[0] if incomplete else "none")


if __name__ == "__main__":
    main()
