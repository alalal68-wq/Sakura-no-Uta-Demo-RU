"""Pre-validate a batch CSV's ru column against the import tool's rules, reporting all issues at once.

Usage: python prevalidate_batch.py BATCH_NNN.csv
"""
import csv
import json
import re
import sys
from pathlib import Path

BATCHES = Path(__file__).resolve().parents[1] / "EXTERNAL_TRANSLATION" / "BATCHES"
JP = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
CYR = re.compile(r"[А-Яа-яЁё]")
LETTER = re.compile(r"[A-Za-zА-Яа-яЁё\u3040-\u30ff\u4e00-\u9fff]")

def main():
    name = Path(sys.argv[1]).name
    path = BATCHES / name
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    issues = []
    for i, r in enumerate(rows):
        ru = r["ru"]
        ja = r["ja"].strip()
        en = r["en"].strip()
        rid = r["id"]
        idx = f"[{i:03d}] {rid[:8]}"
        if ru.strip() == "__EMPTY__":
            if ja or en:
                issues.append(f"{idx}: __EMPTY__ on non-empty source (ja={ja!r} en={en!r})")
            continue
        if not ru.strip():
            issues.append(f"{idx}: EMPTY ru")
            continue
        if "\ufffd" in ru or "\x00" in ru:
            issues.append(f"{idx}: replacement/null char")
        if any(ord(c) < 32 and c not in "\n\r\t" for c in ru):
            issues.append(f"{idx}: control char")
        if JP.search(ru):
            issues.append(f"{idx}: Japanese chars in ru: {ru[:40]!r}")
        substantive_source = re.sub(r"[\s・…。、｡!?！？.\-—…「」『』]", "", ja or en)
        if substantive_source and not CYR.search(ru):
            issues.append(f"{idx}: no Cyrillic: {ru[:40]!r}")
    if issues:
        print(f"=== {name}: {len(issues)} issues ===")
        for x in issues:
            print(x)
    else:
        print(f"=== {name}: OK ({len(rows)} rows) ===")

if __name__ == "__main__":
    main()
