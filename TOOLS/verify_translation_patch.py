"""Independently verify the current PFS.003 against PATCH/resources and the database."""
from __future__ import annotations

import csv
import hashlib
import json
import re
import struct
from collections import Counter, defaultdict
from pathlib import Path

from build_translation_patch import container_at, ja_signature
from extract_translation import DataParser, command_name, iter_strings, language_strings, named, speaker_strings, walk_strings
from list_pfs import read_archive
from validate_ui_artwork import load_reviewed_artwork

BASE = Path(__file__).resolve().parents[1]
PACKAGE = BASE / "PATCH" / "sakuranouta_demo.pfs.003"
REPORT = BASE / "REPORTS" / "translation_patch_build.json"
OUT = BASE / "REPORTS" / "translation_patch_verification.json"
ACTIVE = {"REVIEWED", "TESTED"}


def verify_literal_edits(original, translated, expected_changes):
    before = list(iter_strings(original))
    after = list(iter_strings(translated))
    if len(before) != len(after):
        raise ValueError("String literal count changed")
    for source, result in zip(before, after):
        if result.value != expected_changes.get(source.start, source.value):
            raise ValueError(f"Unexpected literal edit at character {source.start}")
    def skeleton(text, nodes):
        pieces = []
        position = 0
        for node in nodes:
            pieces.extend((text[position:node.start], "<STRING>"))
            position = node.end
        pieces.append(text[position:])
        return "".join(pieces)
    if skeleton(original, before) != skeleton(translated, after):
        raise ValueError("Non-string data/commands changed")


def main() -> None:
    build = json.loads(REPORT.read_text(encoding="utf-8"))
    entries, index_data, magic = read_archive(PACKAGE)
    if magic != b"pf8" or len(entries) != len(build["resources"]):
        raise ValueError("Archive/resource count mismatch (pf8 required)")
    if len({entry["name"].casefold() for entry in entries}) != len(entries):
        raise ValueError("Duplicate archive paths")
    position = 4
    triples = []
    for entry in entries:
        if "\\\\" in entry["name"] or any(p in {"", ".", ".."} for p in entry["name"].split("\\")):
            raise ValueError("Noncanonical archive path")
        triples.append(position + 4 + len(entry["name"].encode("utf-8")))
        position += 16 + len(entry["name"].encode("utf-8"))
        if entry["unknown"] != 0:
            raise ValueError("Nonzero archive flags")
    expected_tail = struct.pack("<I", len(entries) + 1)
    expected_tail += b"".join(struct.pack("<Q", offset) for offset in triples + [0])
    expected_tail += struct.pack("<I", position)
    if index_data[position:] != expected_tail:
        raise ValueError("PFS tail-table mismatch")
    xor_key = hashlib.sha1(index_data).digest()
    if xor_key.hex() != build["container"]["index_sha1"]:
        raise ValueError("Index SHA-1 mismatch")
    stats = Counter()
    expected_offset = 7 + len(index_data)
    with PACKAGE.open("rb") as stream:
        for entry, resource in zip(entries, build["resources"]):
            if entry["offset"] != expected_offset:
                raise ValueError(f"Noncontiguous payload: {entry['name']}")
            if entry["name"] != resource["name"] or entry["size"] != resource["size"]:
                raise ValueError(f"Catalog mismatch: {entry['name']}")
            stream.seek(entry["offset"])
            encrypted = stream.read(entry["size"])
            data = bytes(value ^ xor_key[index % 20] for index, value in enumerate(encrypted))
            if hashlib.sha256(data).hexdigest() != resource["sha256"]:
                raise ValueError(f"Payload hash mismatch: {entry['name']}")
            if data != (BASE / resource["output"]).read_bytes():
                raise ValueError(f"Resource file mismatch: {entry['name']}")
            expected_offset += entry["size"]
            stats["payloads"] += 1
    if expected_offset != PACKAGE.stat().st_size:
        raise ValueError("Archive size does not match final payload")
    if hashlib.sha256(PACKAGE.read_bytes()).hexdigest() != build["package_sha256"]:
        raise ValueError("Package hash differs from build report")

    artwork, artwork_metadata = load_reviewed_artwork()
    if artwork_metadata != build.get("ui_artwork"):
        raise ValueError("UI manifest or visual approval changed since build")
    expected_ui = {entry["name"]: (entry, data, checks) for entry, data, checks in artwork}
    packaged_ui = {r["name"].replace(chr(92), "/"): r for r in build["resources"] if r["kind"] == "ui_png"}
    if set(packaged_ui) != set(expected_ui):
        raise ValueError("Packaged UI differs from reviewed manifest")
    for name, resource in packaged_ui.items():
        entry, data, checks = expected_ui[name]
        if resource["source_archive"] != entry["source_archive"] or (BASE / resource["output"]).read_bytes() != data:
            raise ValueError(f"Reviewed UI payload mismatch: {name}")
        stats["ui_png_files"] += 1
        stats["ui_label_regions"] += checks["regions"]
        stats["ui_images_outside_label_pixels_unchanged"] += 1
    if any(r["kind"] not in {"ast", "tbl", "code", "ui_png"} for r in build["resources"]):
        raise ValueError("Unknown resource kind")

    with (BASE / "TRANSLATION" / "translation_database.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if hashlib.sha256((BASE / "TRANSLATION/translation_database.csv").read_bytes()).hexdigest() != build["database_sha256"]:
        raise ValueError("Database changed since the build")
    by_file = defaultdict(list)
    for row in rows:
        by_file[(row["archive"], row["file"])].append(row)
    resources = {(resource["source_archive"], resource["name"].replace("\\", "/")): resource for resource in build["resources"]}
    overrides = {file for archive, file in resources if archive == "sakuranouta_demo.pfs.002"}

    def effective(row):
        return "sakuranouta_demo.pfs.002" if row["file"] in overrides else row["archive"]

    def resource_text(row):
        key = (effective(row), row["file"])
        if key not in resources:
            raise ValueError(f"Missing translated resource: {key}")
        return (BASE / resources[key]["output"]).read_bytes().decode("utf-8")

    ast_groups = defaultdict(list)
    for row in rows:
        if row["archive"] == "sakuranouta_demo.pfs" and row["file"] in overrides:
            continue
        if row["status"] in ACTIVE and row["ru"] and row["kind"] in {"ast_text", "ast_select", "speaker", "savetitle"}:
            ast_groups[(effective(row), row["file"])].append(row)
    for key, selected in sorted(ast_groups.items()):
        text = resource_text(selected[0])
        source = BASE / "EXTRACTED" / "decoded" / key[0] / Path(*key[1].split("/"))
        original = source.read_bytes().decode("utf-8")
        if text.count('{"rt2"}') != original.count('{"rt2"}'):
            raise ValueError(f"rt2 count changed: {key}")
        if ja_signature(key[0], key[1], original) != ja_signature(key[0], key[1], text):
            raise ValueError(f"Japanese text changed: {key}")
        root = DataParser(text).parse()["ast"]
        original_root = DataParser(original).parse()["ast"]
        original_blocks = {str(f.key.value): f.value for f in original_root.fields if f.key is not None}
        expected_changes = {}
        blocks = {str(field.key.value): field.value for field in root.fields if field.key is not None and field.key.kind == "string"}
        groups = defaultdict(list)
        for row in selected:
            if row["kind"] in {"ast_text", "ast_select"}:
                match = re.match(r"(.+)\[(\d+)\]$", row["location"])
                groups[(row["block"], match.group(1), "text")].append(row)
            elif row["kind"] == "speaker":
                match = re.match(r"(.+)\.name\[(\d+)\]$", row["location"])
                groups[(row["block"], match.group(1), "speaker")].append(row)
        for (block_id, path, kind), items in groups.items():
            items.sort(key=lambda row: int(re.search(r"\[(\d+)\]$", row["location"]).group(1)))
            languages = named(container_at(blocks[block_id], path))
            original_languages = named(container_at(original_blocks[block_id], path))
            if kind == "text":
                original_nodes = language_strings(original_languages["en"])
                joined = "".join(r["ru"] for r in items)
                if len(original_nodes) == 1:
                    expected_values = [joined]
                elif len(original_nodes) == len(items):
                    expected_values = [r["ru"] for r in items]
                elif original_nodes:
                    expected_values = [joined] + [""] * (len(original_nodes) - 1)
                else:
                    raise ValueError("Missing original English text literals")
                if len(original_nodes) != len(expected_values):
                    raise ValueError("Incomplete translation group")
                expected_changes.update((n.start, v) for n, v in zip(original_nodes, expected_values))
                nodes = language_strings(languages["en"])
                if len(nodes) != len(expected_values):
                    raise ValueError("Translated English literal count changed")
                assert [node.value for node in nodes] == expected_values, (key, block_id, path)
                stats["text_records"] += len(items)
            else:
                nodes = speaker_strings(languages["en"], "en")
                original_nodes = speaker_strings(original_languages["en"], "en")
                for row in items:
                    index = int(re.search(r"\[(\d+)\]$", row["location"]).group(1))
                    expected_changes[original_nodes[index - 1].start] = row["ru"]
                    if index > len(nodes):
                        raise ValueError(f"Missing speaker node: {key}:{block_id}:{row['location']} of {len(nodes)}")
                    assert nodes[index - 1].value == row["ru"], (key, block_id, path, index)
                    stats["speaker_records"] += 1
        for row in selected:
            if row["kind"] != "savetitle":
                continue
            block = blocks[row["block"]]
            commands = [field.value for field in block.fields if field.key is None and field.value.kind == "table" and command_name(field.value) == "savetitle"]
            position = int(re.fullmatch(r"savetitle\[(\d+)\]", row["location"]).group(1))
            original_commands = [f.value for f in original_blocks[row["block"]].fields if f.key is None and f.value.kind == "table" and command_name(f.value) == "savetitle"]
            expected_changes[named(original_commands[position - 1])["en"].start] = row["ru"]
            assert named(commands[position - 1])["en"].value == row["ru"]
            stats["savetitle_records"] += 1
        verify_literal_edits(original, text, expected_changes)
        stats["ast_files_all_nontranslation_data_unchanged"] += 1
        stats["ast_files"] += 1

    table_key = ("sakuranouta_demo.pfs", "system/table/list_windows_en.tbl")
    table = DataParser(resource_text({"archive": table_key[0], "file": table_key[1]})).parse()["lang"]
    table_values = {".".join(path): node.value for path, node in walk_strings(table)}
    original_table_text = (BASE / "EXTRACTED/decoded" / table_key[0] / table_key[1]).read_bytes().decode("utf-8")
    original_table = DataParser(original_table_text).parse()["lang"]
    original_table_nodes = {".".join(path): node for path, node in walk_strings(original_table)}
    table_changes = {}
    for row in rows:
        if row["status"] in ACTIVE and row["ru"] and row["kind"] in {"uihelp", "table_extra"}:
            assert table_values[row["location"]] == row["ru"], row["id"]
            table_changes[original_table_nodes[row["location"]].start] = row["ru"]
            stats["table_records"] += 1
    verify_literal_edits(original_table_text, resource_text({"archive": table_key[0], "file": table_key[1]}), table_changes)
    for (archive, file), items in by_file.items():
        selected = [r for r in items if r["status"] in ACTIVE and r["ru"] and r["kind"] == "code_japanese"]
        if not selected:
            continue
        original = (BASE / "EXTRACTED/decoded" / archive / file).read_bytes().decode("utf-8")
        verify_literal_edits(original, resource_text(selected[0]), {int(r["char_offset"]): r["ru"] for r in selected})
        stats["code_records"] += len(selected)
    stats["code_files"] = sum(resource["kind"] == "code" for resource in build["resources"])
    result = {
        "status": "PASS",
        "format": "pf8",
        "tail_table_verified": True,
        "xor_resets_per_resource": True,
        "index_sha1": xor_key.hex(),
        "runtime_acceptance": "NOT_IMPLIED_BY_OFFLINE_VERIFICATION",
        "package_sha256": build["package_sha256"],
        "files": len(entries),
        "package_size": PACKAGE.stat().st_size,
        "statistics": dict(stats),
        "ui_artwork": artwork_metadata,
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
