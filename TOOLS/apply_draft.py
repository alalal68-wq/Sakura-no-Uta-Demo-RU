"""Apply a translation draft JSON ({id: ru}) into a batch CSV, preserving everything else.

Usage: python apply_draft.py BATCH_NNN.json

Reads WORK/translation_drafts/BATCH_NNN.json and EXTERNAL_TRANSLATION/BATCHES/BATCH_NNN.csv,
writes ru for every id present in the draft, keeps all other columns/rows/order byte-identical
except the ru field. Requires the draft to cover every row's id exactly (no missing, no extra).
"""
import csv
import io
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DRAFTS = BASE / "WORK" / "translation_drafts"
BATCHES = BASE / "EXTERNAL_TRANSLATION" / "BATCHES"
COLUMNS = ("file", "id", "ja", "en", "ru", "context", "status")


def csv_bytes(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def main():
    name = Path(sys.argv[1]).stem
    draft_path = DRAFTS / f"{name}.json"
    batch_path = BATCHES / f"{name}.csv"
    if not draft_path.exists() or not batch_path.exists():
        raise SystemExit(f"Missing draft or batch for {name}")

    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    with batch_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        rows = list(reader)
    if tuple(fields) != COLUMNS:
        raise SystemExit(f"Unexpected columns in {batch_path}: {fields}")

    ids = [r["id"] for r in rows]
    missing = [i for i in ids if i not in draft]
    extra = [i for i in draft if i not in set(ids)]
    # Also detect keys that don't look like real 24-hex-char IDs (placeholder/bogus).
    fake = [i for i in draft if not re.fullmatch(r"[0-9a-f]{24}", i)]
    if missing or extra or fake:
        raise SystemExit(f"ID mismatch for {name}: missing={missing} extra={extra} fake={fake}")
    if len(draft) != len(rows):
        raise SystemExit(f"Draft count {len(draft)} != rows {len(rows)}")

    for row in rows:
        row["ru"] = draft[row["id"]]

    data = csv_bytes(fields, rows)
    # Preserve the original BOM/encoding: batches are utf-8-sig. Keep as utf-8-sig.
    batch_path.write_bytes(data)
    print(f"Applied {len(rows)} ru values to {batch_path}")


if __name__ == "__main__":
    main()
