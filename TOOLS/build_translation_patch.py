"""Build a runtime-compatible pf8 patch from reviewed records; preserve originals."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from extract_translation import (
    DataParser, command_name, extract_ast, iter_strings, language_strings,
    named, positional, speaker_strings, walk_strings,
)
from make_test_pfs import write_pf8
from validate_ui_artwork import load_reviewed_artwork

BASE = Path(__file__).resolve().parents[1]
DECODED = BASE / "EXTRACTED" / "decoded"
DATABASE = BASE / "TRANSLATION" / "translation_database.csv"
OUT = BASE / "PATCH"
RESOURCES = OUT / "resources"
PACKAGE = OUT / "sakuranouta_demo.pfs.003"
REPORT = BASE / "REPORTS" / "translation_patch_build.json"
LANGUAGES = ("ja", "en", "cn", "tw")
ACTIVE = {"REVIEWED", "TESTED"}


def quote_string(value: str) -> str:
    escapes = {"\\": "\\\\", "\"": "\\\"", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
    return "\"" + "".join(escapes.get(char, char) for char in value) + "\""


def apply_replacements(text: str, replacements: list[tuple[int, int, str]]) -> str:
    result = text
    previous_start = len(text)
    for start, end, replacement in sorted(replacements, reverse=True):
        if end > previous_start:
            raise ValueError("Overlapping string replacements")
        result = result[:start] + replacement + result[end:]
        previous_start = start
    return result


def add_replacement(replacements: list, node, value: str) -> bool:
    if node.kind != "string":
        raise ValueError("Translation target is not a string")
    literal = quote_string(value)
    if node.value == value:
        return False
    replacements.append((node.start, node.end, literal))
    return True


def container_at(block, path: str):
    result = block
    for part in path.split("."):
        result = named(result)[part]
    return result


def ja_signature(archive: str, file: str, text: str):
    records, _, _ = extract_ast(archive, file, text)
    return [(row["kind"], row["block"], row["location"], row["ja"]) for row in records]


def translate_ast(archive: str, file: str, text: str, all_rows: list[dict], selected: list[dict]):
    root = DataParser(text).parse()
    ast = root["ast"]
    blocks = {str(field.key.value): field.value for field in ast.fields if field.key is not None and field.key.kind == "string"}
    replacements = []
    applied = Counter()
    text_groups = defaultdict(list)
    for row in all_rows:
        if row["kind"] in {"ast_text", "ast_select"}:
            match = re.match(r"(.+)\[(\d+)\]$", row["location"])
            if match:
                text_groups[(row["block"], match.group(1))].append(row)
    selected_groups = defaultdict(list)
    for row in selected:
        if row["kind"] in {"ast_text", "ast_select"}:
            match = re.match(r"(.+)\[(\d+)\]$", row["location"])
            if match:
                selected_groups[(row["block"], match.group(1))].append(row)
    for (block_id, path), rows in sorted(selected_groups.items()):
        complete = [row for row in text_groups[(block_id, path)] if not row["notes"].startswith("EMPTY_LITERAL:")]
        if len(rows) != len(complete) or any(row["status"] not in ACTIVE or not row["ru"] for row in complete):
            raise ValueError(f"Partially translated text block: {file}:{block_id}:{path}")
        rows.sort(key=lambda row: int(re.search(r"\[(\d+)\]$", row["location"]).group(1)))
        container = container_at(blocks[block_id], path)
        languages = named(container)
        if "en" not in languages or languages["en"].kind != "table":
            raise ValueError(f"Missing English text table: {file}:{block_id}:{path}")
        nodes = language_strings(languages["en"])
        if len(nodes) == 1:
            values = [(nodes[0], "".join(row["ru"] for row in rows))]
        elif len(nodes) == len(rows):
            values = list(zip(nodes, [row["ru"] for row in rows]))
        elif nodes:
            # JA ruby and EN emphasis can split the same sentence differently.
            # Keep the EN commands and literal count; emit the complete Russian
            # sentence once, without applying misplaced EN emphasis to fragments.
            values = [(nodes[0], "".join(row["ru"] for row in rows))]
            values.extend((node, "") for node in nodes[1:])
            applied["resegmented_text_groups"] += 1
        else:
            raise ValueError(f"Missing English text literals: {file}:{block_id}:{path}")
        for node, value in values:
            if add_replacement(replacements, node, value):
                applied["text_literals"] += 1
        applied["text_records"] += len(rows)

    speaker_groups = defaultdict(list)
    for row in selected:
        if row["kind"] != "speaker":
            continue
        match = re.match(r"(.+)\.name\[(\d+)\]$", row["location"])
        if not match:
            raise ValueError(f"Unexpected speaker location: {row['location']}")
        speaker_groups[(row["block"], match.group(1))].append((int(match.group(2)), row))
    for (block_id, path), rows in sorted(speaker_groups.items()):
        container = container_at(blocks[block_id], path)
        languages = named(container)
        nodes = speaker_strings(languages["en"], "en")
        for index, row in rows:
            if add_replacement(replacements, nodes[index - 1], row["ru"]):
                applied["speaker_literals"] += 1
            applied["speaker_records"] += 1

    for row in selected:
        if row["kind"] != "savetitle":
            continue
        match = re.fullmatch(r"savetitle\[(\d+)\]", row["location"])
        position = int(match.group(1))
        block = blocks[row["block"]]
        commands = [field.value for field in block.fields if field.key is None and field.value.kind == "table" and command_name(field.value) == "savetitle"]
        node = named(commands[position - 1])["en"]
        if add_replacement(replacements, node, row["ru"]):
            applied["savetitle_literals"] += 1
        applied["savetitle_records"] += 1
    if not replacements:
        return None, applied
    translated = apply_replacements(text, replacements)
    DataParser(translated).parse()
    if ja_signature(archive, file, text) != ja_signature(archive, file, translated):
        raise ValueError(f"Japanese source changed: {file}")
    return translated, applied


def translate_table(text: str, selected: list[dict]) -> tuple[str, int]:
    root = DataParser(text).parse()["lang"]
    nodes = {path: node for path, node in walk_strings(root)}
    replacements = []
    applied = 0
    for row in selected:
        path = tuple(row["location"].split("."))
        if path not in nodes:
            raise ValueError(f"Missing table string: {row['location']}")
        if add_replacement(replacements, nodes[path], row["ru"]):
            applied += 1
    result = apply_replacements(text, replacements)
    DataParser(result).parse()
    return result, applied


def translate_code(text: str, selected: list[dict]) -> tuple[str, int]:
    replacements = []
    for row in selected:
        parser = DataParser(text)
        parser.pos = int(row["char_offset"])
        node = parser.parse_value()
        if node.kind != "string" or node.value != row["ja"] or node.end - node.start != int(row["char_length"]):
            raise ValueError(f"Changed code literal: {row['file']}:{row['line']}")
        add_replacement(replacements, node, row["ru"])
    result = apply_replacements(text, replacements)
    list(iter_strings(result))
    return result, len(replacements)


def main() -> None:
    import csv

    manifest = json.loads((BASE / "REPORTS" / "decoded_resources_manifest.json").read_text(encoding="utf-8"))
    sources = {(entry["archive"], entry["name"].replace("\\", "/")): BASE / entry["output"] for entry in manifest}
    with DATABASE.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    by_source = defaultdict(list)
    for row in rows:
        by_source[(row["archive"], row["file"])].append(row)
    overrides = {file for archive, file in sources if archive == "sakuranouta_demo.pfs.002"}
    resources = []
    build_stats = Counter()

    ast_files = {key for key, items in by_source.items() if any(row["kind"] in {"ast_text", "ast_select", "speaker", "savetitle"} and row["status"] in ACTIVE and row["ru"] for row in items)}
    for archive, file in sorted(ast_files):
        effective_archive = "sakuranouta_demo.pfs.002" if file in overrides else archive
        if (effective_archive, file) != (archive, file):
            continue
        if (effective_archive, file) not in by_source:
            raise ValueError(f"Missing override records: {file}")
        all_rows = by_source[(effective_archive, file)]
        selected = [row for row in all_rows if row["status"] in ACTIVE and row["ru"] and row["kind"] in {"ast_text", "ast_select", "speaker", "savetitle"}]
        if not selected:
            continue
        source_path = sources[(effective_archive, file)]
        text = source_path.read_bytes().decode("utf-8")
        translated, stats = translate_ast(effective_archive, file, text, all_rows, selected)
        if translated is None:
            continue
        data = translated.encode("utf-8")
        resources.append({"package_name": file.replace("/", "\\"), "data": data, "size": len(data), "source_archive": effective_archive, "kind": "ast"})
        build_stats.update(stats)
        build_stats["ast_files"] += 1

    table_file = "system/table/list_windows_en.tbl"
    table_rows = [row for row in rows if row["status"] in ACTIVE and row["ru"] and row["kind"] in {"uihelp", "table_extra"}]
    table_text = sources[("sakuranouta_demo.pfs", table_file)].read_bytes().decode("utf-8")
    translated, applied = translate_table(table_text, table_rows)
    data = translated.encode("utf-8")
    resources.append({"package_name": table_file.replace("/", "\\"), "data": data, "size": len(data), "source_archive": "sakuranouta_demo.pfs", "kind": "tbl"})
    build_stats["table_literals"] += applied
    build_stats["tbl_files"] += 1

    for (archive, file), items in sorted(by_source.items()):
        selected = [row for row in items if row["status"] in ACTIVE and row["ru"] and row["kind"] == "code_japanese"]
        if not selected:
            continue
        text = sources[(archive, file)].read_bytes().decode("utf-8")
        translated, applied = translate_code(text, selected)
        if translated == text:
            continue
        data = translated.encode("utf-8")
        resources.append({"package_name": file.replace("/", "\\"), "data": data, "size": len(data), "source_archive": archive, "kind": "code"})
        build_stats["code_literals"] += applied
        build_stats["code_files"] += 1

    artwork, artwork_metadata = load_reviewed_artwork()
    for entry, data, checks in artwork:
        resources.append({"package_name": entry["name"].replace("/", "\\"), "data": data,
                          "size": len(data), "source_archive": entry["source_archive"], "kind": "ui_png"})
        build_stats["ui_png_files"] += 1
        build_stats["ui_label_regions"] += checks["regions"]
    if len({r["package_name"].casefold() for r in resources}) != len(resources):
        raise ValueError("Duplicate package resource path")
    resources.sort(key=lambda resource: resource["package_name"])
    RESOURCES.mkdir(parents=True, exist_ok=True)
    resource_records = []
    for resource in resources:
        target = RESOURCES / Path(*resource["package_name"].split("\\"))
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or target.read_bytes() != resource["data"]:
            target.write_bytes(resource["data"])
        resource_records.append({
            "name": resource["package_name"],
            "source_archive": resource["source_archive"],
            "kind": resource["kind"],
            "size": resource["size"],
            "sha256": hashlib.sha256(resource["data"]).hexdigest(),
            "output": str(target.relative_to(BASE)),
        })
    temporary = PACKAGE.with_suffix(PACKAGE.suffix + ".building")
    container = write_pf8([(r["package_name"], r["data"]) for r in resources], temporary)
    if PACKAGE.exists() and PACKAGE.read_bytes() == temporary.read_bytes():
        temporary.unlink()
    else:
        temporary.replace(PACKAGE)
    result = {
        "status": "PARTIAL_TRANSLATION" if any(r["status"] == "TODO" for r in rows) else "REQUIRES_FULL_RUNTIME_QA",
        "database_sha256": hashlib.sha256(DATABASE.read_bytes()).hexdigest(),
        "package": str(PACKAGE.relative_to(BASE)),
        "format": "pf8",
        "container": container,
        "files": len(resources),
        "payload_bytes": sum(resource["size"] for resource in resources),
        "package_size": PACKAGE.stat().st_size,
        "package_sha256": hashlib.sha256(PACKAGE.read_bytes()).hexdigest(),
        "statistics": dict(build_stats),
        "ui_artwork": artwork_metadata,
        "resources": resource_records,
    }
    REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Built {PACKAGE} with {len(resources)} verified resources")
    print("Statistics:", dict(build_stats))
    print("Package SHA-256:", result["package_sha256"])


if __name__ == "__main__":
    main()
