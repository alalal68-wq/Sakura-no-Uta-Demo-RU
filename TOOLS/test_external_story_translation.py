"""Offline external CSV round-trip tests. Synthetic Russian exists only in temp files.

Never writes to the live DB, PROGRESS, export templates or either game package.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import shutil
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

import external_story_translation as tool

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE / "EXTERNAL_TRANSLATION"


class ExternalStoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="sakura_external_csv_qa_")
        cls.base = Path(cls.temp.name)
        cls.root = cls.base / "EXTERNAL_TRANSLATION"
        cls.manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        shutil.copytree(ROOT / "ORIGINALS", cls.root / "ORIGINALS")
        for name in ("manifest.json", "manifest.sha256"):
            shutil.copy2(ROOT / name, cls.root / name)
        for source in cls.manifest["source_asts"]:
            target = cls.base / source["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(BASE / source["path"], target)
        cls.db = cls.base / "TRANSLATION/translation_database.csv"
        cls.db.parent.mkdir(parents=True)
        cls.progress = cls.base / "PROGRESS.md"
        cls.original_db = (ROOT / cls.manifest["database_snapshot"]).read_bytes()
        cls.fields, cls.db_rows = tool.read_csv(ROOT / cls.manifest["database_snapshot"])
        cls.template_fields, cls.empty_rows = tool.read_csv(ROOT / cls.manifest["batches"][0]["template"])
        cls.batch = cls.base / "RETURNED/batch_001.csv"
        cls.batch.parent.mkdir(parents=True)
        cls.filled = copy.deepcopy(cls.empty_rows)
        for n, row in enumerate(cls.filled):
            row["ru"] = f'СИНТЕТИЧЕСКАЯ ПРОВЕРКА ФОРМАТА {n}: «кавычки», "текст", \\ путь\nстрока\tтабуляция.'

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.db.write_bytes(self.original_db)
        self.progress.write_text("# Temporary QA progress\n\nExisting contents.\n", encoding="utf-8")
        self.batch.write_bytes(tool.csv_bytes(tool.COLUMNS, self.filled))

    def check(self):
        return tool.check_import(self.root, self.batch, self.db, self.base)

    def test_inventory_exact_missing_ids_and_order(self):
        decisions = json.loads((ROOT / self.manifest["decisions"]).read_text(encoding="utf-8"))["decisions"]
        missing, _, pending = tool.select_missing(self.db_rows, decisions)
        self.assertFalse(pending)
        exported, owners = [], {}
        for batch in self.manifest["batches"]:
            self.assertTrue(300 <= batch["records"] <= 500)
            template = ROOT / batch["template"]
            editable = ROOT / batch["editable"]
            self.assertEqual(tool.digest(template.read_bytes()), batch["template_sha256"])
            self.assertEqual(editable.read_bytes(), template.read_bytes())
            fields, rows = tool.read_csv(editable)
            self.assertEqual(tuple(fields), tool.COLUMNS)
            self.assertEqual([r["id"] for r in rows], batch["ids"])
            self.assertTrue(all(not r["ru"] and r["status"] == "TODO" for r in rows))
            for row in rows:
                context = json.loads(row["context"])
                self.assertTrue(context["ja_complete"] or context["en_complete"])
                self.assertIn(row["id"], context["group_ids"])
                key = (context["archive"], row["file"], context["block"], context["location"].rsplit("[", 1)[0])
                if key in owners:
                    self.assertEqual(owners[key], batch["name"])
                owners[key] = batch["name"]
            exported.extend(r["id"] for r in rows)
        self.assertEqual(len(exported), 9386)
        self.assertEqual(len(exported), len(set(exported)))
        self.assertEqual(exported, [r["id"] for r in missing])
        self.assertEqual(len({r["file"] for r in missing}), 59)
        for rel, sha in self.manifest["protected_files_unchanged"].items():
            self.assertEqual(tool.digest((BASE / rel).read_bytes()), sha)

    def test_all_24_complete_batches_ast_simulation(self):
        for batch in self.manifest["batches"]:
            with self.subTest(batch=batch["name"]):
                _, rows = tool.read_csv(ROOT / batch["template"])
                for n, row in enumerate(rows):
                    row["ru"] = f"СИНТЕТИЧЕСКАЯ ПРОВЕРКА СЕГМЕНТА {n}."
                path = self.batch.parent / batch["name"]
                path.write_bytes(tool.csv_bytes(tool.COLUMNS, rows))
                report, _, proposed = tool.check_import(self.root, path, self.db, self.base)
                self.assertEqual(report["new_or_promoted_records"], batch["records"])
                self.assertEqual(report["status"], "PASS_STRUCTURAL_NOT_LITERARY_OR_RUNTIME")
                self.assertTrue(report["ast_checks"])
                changed = [r for r, old in zip(proposed, self.db_rows) if r != old]
                self.assertEqual([r["id"] for r in changed], batch["ids"])
                self.assertTrue(all(r["status"] == "DRAFT" for r in changed))
        self.assertEqual(self.db.read_bytes(), self.original_db)

    def test_empty_export_cannot_be_imported(self):
        self.batch.write_bytes(tool.csv_bytes(tool.COLUMNS, self.empty_rows))
        with self.assertRaisesRegex(ValueError, "Missing or invalid Russian"):
            self.check()
        self.assertEqual(self.db.read_bytes(), self.original_db)

    def test_source_columns_immutable(self):
        for field in ("file", "ja", "en", "context", "status"):
            with self.subTest(field=field):
                rows = copy.deepcopy(self.filled)
                rows[0][field] += " changed"
                self.batch.write_bytes(tool.csv_bytes(tool.COLUMNS, rows))
                with self.assertRaisesRegex(ValueError, "Source column changed"):
                    self.check()

    def test_missing_duplicate_unknown_and_reordered_ids(self):
        variants = [self.filled[:-1], self.filled + [self.filled[0]], list(reversed(self.filled))]
        unknown = copy.deepcopy(self.filled)
        unknown[0]["id"] = "0" * 24
        variants.append(unknown)
        for n, rows in enumerate(variants):
            with self.subTest(variant=n):
                self.batch.write_bytes(tool.csv_bytes(tool.COLUMNS, rows))
                with self.assertRaisesRegex(ValueError, "batch IDs"):
                    self.check()

    def test_bad_russian_rejected(self):
        for value in ("", "  ", "TODO", "TBD", "заглушка", "тест", "__EMPTY__", "�", "abc\x00", "abc\x01", "日本語", "English only"):
            with self.subTest(value=repr(value)):
                rows = copy.deepcopy(self.filled)
                rows[0]["ru"] = value
                self.batch.write_bytes(tool.csv_bytes(tool.COLUMNS, rows))
                with self.assertRaises(ValueError):
                    self.check()

    def test_malformed_csv_rejected(self):
        self.batch.write_bytes(b"file,id,ja,en,ru,context,status\na,b,c\n")
        with self.assertRaisesRegex(ValueError, "Malformed CSV"):
            self.check()

    def test_existing_translation_and_source_changes_protected(self):
        for field, value in (("ru", "Не перезаписывать существующий перевод"), ("ja", "modified original")):
            with self.subTest(field=field):
                rows = copy.deepcopy(self.db_rows)
                target = next(r for r in rows if r["id"] == self.filled[0]["id"])
                target[field] = value
                if field == "ru":
                    target["status"] = "REVIEWED"
                self.db.write_bytes(tool.csv_bytes(self.fields, rows, encoding="utf-8"))
                before = self.db.read_bytes()
                with self.assertRaises(ValueError):
                    self.check()
                self.assertEqual(self.db.read_bytes(), before)

    def test_template_manifest_and_snapshot_hashes(self):
        for path in (self.root / "manifest.json", self.root / self.manifest["database_snapshot"], self.root / self.manifest["batches"][0]["template"], self.root / self.manifest["decisions"]):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b" ")
                    with self.assertRaisesRegex(ValueError, "hash mismatch"):
                        self.check()
                finally:
                    path.write_bytes(original)

    def test_draft_apply_backup_progress_idempotency_and_review_promotion(self):
        before_progress = self.progress.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            report = tool.import_batch(self.root, self.batch, self.db, self.base, apply=True, progress=self.progress)
        self.assertTrue(report["applied"])
        self.assertEqual((self.base / report["backup"] / "translation_database.csv").read_bytes(), self.original_db)
        self.assertEqual((self.base / report["backup"] / "PROGRESS.md").read_bytes(), before_progress)
        self.assertIn("DRAFT", self.progress.read_text(encoding="utf-8"))
        self.assertIn("Existing contents.", self.progress.read_text(encoding="utf-8"))
        # The current builder opens the DB as plain UTF-8, not utf-8-sig.
        self.assertFalse(self.db.read_bytes().startswith(b"\xef\xbb\xbf"))
        fields, rows = tool.read_csv(self.db)
        wanted = {r["id"] for r in self.filled}
        for row, original in zip(rows, self.db_rows):
            if row["id"] not in wanted:
                self.assertEqual(row, original)
            else:
                self.assertEqual(row["status"], "DRAFT")
                self.assertTrue(all(row[k] == original[k] for k in fields if k not in {"ru", "status", "notes"}))
        before = self.db.read_bytes(), self.progress.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            replay = tool.import_batch(self.root, self.batch, self.db, self.base, apply=True, progress=self.progress)
        self.assertFalse(replay["applied"])
        self.assertEqual((self.db.read_bytes(), self.progress.read_bytes()), before)
        with contextlib.redirect_stdout(io.StringIO()):
            promoted = tool.import_batch(self.root, self.batch, self.db, self.base, apply=True, reviewed=True, progress=self.progress)
        self.assertTrue(promoted["applied"])
        _, promoted_rows = tool.read_csv(self.db)
        self.assertTrue(all(r["status"] == "REVIEWED" for r in promoted_rows if r["id"] in wanted))


if __name__ == "__main__":
    protected = {p: tool.digest(p.read_bytes()) for p in (BASE / "TRANSLATION/translation_database.csv", BASE / "PROGRESS.md", BASE / "PATCH/sakuranouta_demo.pfs.003")}
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ExternalStoryTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    unchanged = all(tool.digest(path.read_bytes()) == sha for path, sha in protected.items())
    report = {"status": "PASS" if result.wasSuccessful() and unchanged else "FAIL", "tests": result.testsRun,
              "failures": len(result.failures), "errors": len(result.errors), "all_24_batches_synthetic_ast_roundtrip": result.wasSuccessful(),
              "synthetic_data_location": "TemporaryDirectory only; cleaned after tests", "live_database_progress_package_unchanged": unchanged,
              "runtime": "NOT_TESTED", "literary_quality": "NOT_TESTED", "protected_sha256": {str(p.relative_to(BASE)): sha for p, sha in protected.items()}}
    destination = BASE / "REPORTS/external_translation_qa.json"
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["status"] == "PASS" else 1)
