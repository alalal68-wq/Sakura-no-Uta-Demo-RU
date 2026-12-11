"""Export a whole effective scene for contextual translation without changing the DB."""
from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scene")
    args = parser.parse_args()
    with (BASE / "TRANSLATION/translation_database.csv").open(encoding="utf-8", newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if r["file"] == args.scene]
    archive = max(r["archive"] for r in rows)
    rows = [r for r in rows if r["archive"] == archive]
    speakers = {r["block"]: r["ru"] or r["ja"] for r in rows if r["kind"] == "speaker"}
    groups = {}
    for row in rows:
        if row["kind"] in {"ast_text", "ast_select"}:
            groups.setdefault((row["block"], row["kind"]), []).append(row)
    lines = [f"SOURCE: {archive}; {args.scene}", "BLOCK | SPEAKER | SEGMENTS | JA | EN | EXISTING_RU"]
    for (block, kind), group in groups.items():
        group.sort(key=lambda r: int(re.search(r"\[(\d+)\]$", r["location"])[1]))
        lines.append(" | ".join((block + (" SELECT" if kind == "ast_select" else ""), speakers.get(block, ""), str(len(group)),
                                 group[0]["ja_block"].replace("\n", " ⟦⟧ "), group[0]["en_block"].replace("\n", " ⟦⟧ "),
                                 " ⟦⟧ ".join(r["ru"] for r in group))))
    output = BASE / "REPORTS" / ("scene_" + Path(args.scene).stem + "_context.txt")
    output.write_text("\n".join(lines), encoding="utf-8")
    print(output)
    print("Groups:", len(groups), "missing:", sum(any(r["status"] == "TODO" for r in group) for group in groups.values()))


if __name__ == "__main__":
    main()
