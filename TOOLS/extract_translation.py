"""Extract stable Japanese/English translation records from decoded resources."""
from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parents[1]
DECODED = BASE / "EXTRACTED" / "decoded"
DATABASE = BASE / "TRANSLATION" / "translation_database.csv"
REPORT = BASE / "REPORTS" / "translation_extraction.json"
LANGUAGES = ("ja", "en", "cn", "tw")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
NUMBER = re.compile(r"[+-]?(?:0[xX][0-9A-Fa-f]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)")
JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")
INLINE_COMMANDS = {
    "rt", "rt2", "rp", "txruby", "exfont", "extrans", "font", "color",
    "size", "speed", "wait", "line", "indent", "prohibit", "wordparts",
}


@dataclass
class Field:
    key: Value | None
    value: Value
    position: int


@dataclass
class Value:
    kind: str
    value: Any
    start: int
    end: int
    fields: list[Field] = field(default_factory=list)


class DataParser:
    def __init__(self, text: str):
        self.text = text
        self.pos = 0

    def fail(self, message: str) -> None:
        line = self.text.count("\n", 0, self.pos) + 1
        raise ValueError(f"{message} at line {line}, character {self.pos}")

    def skip(self) -> None:
        while True:
            while self.pos < len(self.text) and self.text[self.pos].isspace():
                self.pos += 1
            if self.text.startswith("--", self.pos):
                long_comment = re.match(r"--\[(=*)\[", self.text[self.pos:])
                if long_comment:
                    level = long_comment.group(1)
                    start = self.pos + long_comment.end()
                    closing = "]" + level + "]"
                    end = self.text.find(closing, start)
                    if end < 0:
                        self.fail("Unclosed long comment")
                    self.pos = end + len(closing)
                else:
                    end = self.text.find("\n", self.pos + 2)
                    self.pos = len(self.text) if end < 0 else end + 1
                continue
            if self.text.startswith("//", self.pos):
                end = self.text.find("\n", self.pos + 2)
                self.pos = len(self.text) if end < 0 else end + 1
                continue
            return

    def parse_string(self) -> Value:
        quote = self.text[self.pos]
        start = self.pos
        self.pos += 1
        result = []
        escapes = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
        while self.pos < len(self.text):
            char = self.text[self.pos]
            self.pos += 1
            if char == quote:
                return Value("string", "".join(result), start, self.pos)
            if char in "\r\n":
                self.fail("Unclosed string")
            if char != "\\":
                result.append(char)
                continue
            if self.pos >= len(self.text):
                self.fail("Unclosed escape")
            char = self.text[self.pos]
            self.pos += 1
            if char in escapes:
                result.append(escapes[char])
            elif char in "\\\"'/":
                result.append(char)
            elif char == "z":
                while self.pos < len(self.text) and self.text[self.pos].isspace():
                    self.pos += 1
            elif char == "x":
                digits = self.text[self.pos:self.pos + 2]
                if len(digits) != 2 or not re.fullmatch(r"[0-9A-Fa-f]{2}", digits):
                    self.fail("Invalid hexadecimal escape")
                result.append(chr(int(digits, 16)))
                self.pos += 2
            elif char == "u" and self.pos < len(self.text) and self.text[self.pos] == "{":
                end = self.text.find("}", self.pos + 1)
                if end < 0:
                    self.fail("Invalid Unicode escape")
                result.append(chr(int(self.text[self.pos + 1:end], 16)))
                self.pos = end + 1
            elif char.isdigit():
                digits = char
                while len(digits) < 3 and self.pos < len(self.text) and self.text[self.pos].isdigit():
                    digits += self.text[self.pos]
                    self.pos += 1
                result.append(chr(int(digits, 10)))
            elif char == "\n":
                result.append("\n")
            elif char == "\r":
                if self.pos < len(self.text) and self.text[self.pos] == "\n":
                    self.pos += 1
                result.append("\n")
            else:
                self.fail(f"Unsupported escape \\{char}")
        self.fail("Unclosed string")

    def parse_long_string(self) -> Value:
        match = re.match(r"\[(=*)\[", self.text[self.pos:])
        if not match:
            self.fail("Expected a long string")
        start = self.pos
        closing = "]" + match.group(1) + "]"
        content_start = self.pos + match.end()
        end = self.text.find(closing, content_start)
        if end < 0:
            self.fail("Unclosed long string")
        value = self.text[content_start:end]
        if value.startswith("\r\n"):
            value = value[2:]
        elif value.startswith(("\r", "\n")):
            value = value[1:]
        self.pos = end + len(closing)
        return Value("string", value, start, self.pos)

    def parse_value(self) -> Value:
        self.skip()
        if self.pos >= len(self.text):
            self.fail("Expected a value")
        char = self.text[self.pos]
        if char in "\"'":
            return self.parse_string()
        if char == "[":
            return self.parse_long_string()
        if char == "{":
            return self.parse_table()
        match = NUMBER.match(self.text, self.pos)
        if match:
            raw = match.group(0)
            self.pos = match.end()
            if raw.lower().startswith(("0x", "+0x", "-0x")):
                value: Any = int(raw, 16)
            elif any(char in raw for char in ".eE"):
                value = float(raw)
            else:
                value = int(raw)
            return Value("number", value, match.start(), self.pos)
        match = IDENTIFIER.match(self.text, self.pos)
        if match:
            self.pos = match.end()
            return Value("identifier", match.group(0), match.start(), self.pos)
        self.fail(f"Unexpected character {char!r}")

    def parse_table(self) -> Value:
        start = self.pos
        self.pos += 1
        fields = []
        position = 0
        while True:
            self.skip()
            if self.pos >= len(self.text):
                self.fail("Unclosed table")
            if self.text[self.pos] == "}":
                self.pos += 1
                return Value("table", None, start, self.pos, fields)
            key = None
            if self.text[self.pos] == "[":
                self.pos += 1
                key = self.parse_value()
                self.skip()
                if self.pos >= len(self.text) or self.text[self.pos] != "]":
                    self.fail("Expected ]")
                self.pos += 1
                self.skip()
                if self.pos >= len(self.text) or self.text[self.pos] != "=":
                    self.fail("Expected = after table key")
                self.pos += 1
                value = self.parse_value()
            else:
                match = IDENTIFIER.match(self.text, self.pos)
                if match:
                    saved = self.pos
                    self.pos = match.end()
                    self.skip()
                    if self.pos < len(self.text) and self.text[self.pos] == "=":
                        key = Value("string", match.group(0), match.start(), match.end())
                        self.pos += 1
                        value = self.parse_value()
                    else:
                        self.pos = saved
                        position += 1
                        value = self.parse_value()
                else:
                    position += 1
                    value = self.parse_value()
            fields.append(Field(key, value, position))
            self.skip()
            if self.pos < len(self.text) and self.text[self.pos] in ",;":
                self.pos += 1
                continue
            if self.pos < len(self.text) and self.text[self.pos] == "}":
                continue
            self.fail("Expected a table separator or }")

    def parse(self) -> dict[str, Value]:
        result = {}
        while True:
            self.skip()
            if self.pos == len(self.text):
                return result
            match = IDENTIFIER.match(self.text, self.pos)
            if not match:
                self.fail("Expected a root assignment")
            name = match.group(0)
            self.pos = match.end()
            self.skip()
            if self.pos >= len(self.text) or self.text[self.pos] != "=":
                self.fail("Expected = after root name")
            self.pos += 1
            result[name] = self.parse_value()


def named(table: Value) -> dict[str, Value]:
    return {field.key.value: field.value for field in table.fields if field.key is not None and field.key.kind == "string"}


def positional(table: Value) -> list[Value]:
    return [field.value for field in table.fields if field.key is None]


def command_name(table: Value) -> str | None:
    values = positional(table)
    if values and values[0].kind == "string":
        return values[0].value
    return None


def is_inline_command(table: Value) -> bool:
    command = command_name(table)
    return bool(command and command in INLINE_COMMANDS)


def language_strings(table: Value) -> list[Value]:
    result = []
    for field in table.fields:
        if field.key is not None:
            continue
        value = field.value
        if value.kind == "string":
            result.append(value)
        elif value.kind == "table" and not is_inline_command(value):
            result.extend(item for item in positional(value) if item.kind == "string")
    return result


def speaker_strings(table: Value, language: str) -> list[Value]:
    result = []
    for value in positional(table):
        if value.kind != "table" or is_inline_command(value):
            continue
        names = named(value).get("name")
        if names is None or names.kind != "table":
            continue
        items = [item for item in positional(names) if item.kind == "string"]
        if not items:
            continue
        result.append(items[-1] if language == "en" and len(items) > 1 else items[0])
    return result


def iter_strings(text: str):
    parser = DataParser(text)
    while True:
        parser.skip()
        if parser.pos >= len(text):
            return
        if text[parser.pos] in "\"'":
            yield parser.parse_string()
        elif text.startswith("[[", parser.pos) or re.match(r"\[=\[", text[parser.pos:]):
            yield parser.parse_long_string()
        else:
            parser.pos += 1


def walk_strings(table: Value, path: tuple[str, ...] = ()):
    array_index = 0
    for field in table.fields:
        if field.key is None:
            array_index += 1
            part = str(array_index)
        else:
            part = str(field.key.value)
        current = path + (part,)
        if field.value.kind == "string":
            yield current, field.value
        elif field.value.kind == "table":
            yield from walk_strings(field.value, current)


def record_id(archive: str, file: str, kind: str, block: str, location: str) -> str:
    identity = "\0".join((archive, file, kind, block, location))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]


def make_record(archive: str, file: str, kind: str, block: str, location: str,
                values: dict[str, str], text: str, node: Value, alignment: str = "ok") -> dict[str, Any]:
    source_language = next(language for language in LANGUAGES if language in values)
    if values[source_language] != node.value:
        raise ValueError(f"Source language mismatch: {file}:{location}")
    return {
        "id": record_id(archive, file, kind, block, location),
        "archive": archive,
        "file": file,
        "source_language": source_language,
        "kind": kind,
        "block": block,
        "location": location,
        "line": text.count("\n", 0, node.start) + 1,
        "char_offset": node.start,
        "char_length": node.end - node.start,
        "ja": values.get("ja", ""),
        "en": values.get("en", ""),
        "cn": values.get("cn", ""),
        "tw": values.get("tw", ""),
        "ru": "",
        "status": "TODO",
        "alignment": alignment,
        "notes": "",
    }


def extract_ast(archive: str, file: str, text: str) -> tuple[list[dict], Counter, list[str]]:
    root = DataParser(text).parse()
    ast = root.get("ast")
    if ast is None or ast.kind != "table":
        raise ValueError(f"Missing AST table: {file}")
    records = []
    stats = Counter()
    mismatches = []

    def language_container(table: Value, block: str, path: tuple[str, ...]):
        children = named(table)
        if any(language in children and children[language].kind == "table" for language in LANGUAGES):
            before = len(records)
            stats["language_containers"] += 1
            values = {language: language_strings(children[language]) if language in children and children[language].kind == "table" else [] for language in LANGUAGES}
            context = {language: "\n".join(node.value for node in nodes) for language, nodes in values.items()}
            lengths = {language: len(nodes) for language, nodes in values.items()}
            alignment = "ok" if len(set(lengths.values())) == 1 else "length_mismatch"
            if alignment != "ok":
                mismatches.append(f"{file}:{block}:{'.'.join(path)}:{lengths}")
            for index in range(max(lengths.values(), default=0)):
                available = {language: nodes[index].value for language, nodes in values.items() if index < len(nodes)}
                node = next((nodes[index] for nodes in values.values() if index < len(nodes)), None)
                if node is None:
                    continue
                location = ".".join(path) + f"[{index + 1}]"
                record = make_record(archive, file, "ast_" + "_".join(path), block, location, available, text, node, alignment)
                record["ja_block"] = context.get("ja", "")
                record["en_block"] = context.get("en", "")
                records.append(record)
                stats["language_strings"] += 1
            speakers = {language: speaker_strings(children[language], language) if language in children and children[language].kind == "table" else [] for language in LANGUAGES}
            speaker_lengths = {language: len(nodes) for language, nodes in speakers.items()}
            speaker_alignment = "ok" if len(set(speaker_lengths.values())) == 1 else "length_mismatch"
            if speaker_alignment != "ok":
                mismatches.append(f"{file}:{block}:{'.'.join(path)}:speaker:{speaker_lengths}")
            for index in range(max(speaker_lengths.values(), default=0)):
                available = {language: nodes[index].value for language, nodes in speakers.items() if index < len(nodes)}
                node = next((nodes[index] for nodes in speakers.values() if index < len(nodes)), None)
                if node is None:
                    continue
                location = ".".join(path) + f".name[{index + 1}]"
                records.append(make_record(archive, file, "speaker", block, location, available, text, node, speaker_alignment))
                stats["speaker_records"] += 1
            if len(records) == before:
                stats["empty_language_containers"] += 1
            return
        for field in table.fields:
            if field.key is not None and field.value.kind == "table":
                language_container(field.value, block, path + (str(field.key.value),))

    for field in ast.fields:
        if field.key is None or field.value.kind != "table":
            continue
        block = str(field.key.value)
        if block == "label":
            continue
        table = field.value
        language_container(table, block, ())
        for command_field in table.fields:
            if command_field.key is not None or command_field.value.kind != "table":
                continue
            command = command_name(command_field.value)
            if not command:
                continue
            stats["command_" + command] += 1
            if command != "savetitle":
                continue
            attributes = named(command_field.value)
            if "text" not in attributes:
                continue
            values = {"ja": attributes["text"].value}
            for language in ("en", "cn", "tw"):
                if language in attributes and attributes[language].kind == "string":
                    values[language] = attributes[language].value
            location = f"savetitle[{command_field.position}]"
            records.append(make_record(archive, file, "savetitle", block, location, values, text, attributes["text"]))
            stats["savetitle_records"] += 1
    return records, stats, mismatches


def extract_tables(root: Path) -> tuple[list[dict], Counter]:
    tables = {}
    texts = {}
    for language in LANGUAGES:
        file = f"system/table/list_windows_{language}.tbl"
        text = (root / file).read_bytes().decode("utf-8")
        parsed = DataParser(text).parse()
        tables[language] = parsed["lang"]
        texts[language] = text
    paths = set()
    for table in tables.values():
        uihelp = named(table).get("uihelp")
        if uihelp is None:
            raise ValueError("Missing lang.uihelp")
        paths.update(path for path, _ in walk_strings(uihelp, ("uihelp",)))
    records = []
    stats = Counter()
    for path in sorted(paths):
        nodes = {}
        values = {}
        for language in LANGUAGES:
            uihelp = named(tables[language])["uihelp"]
            matches = [node for candidate, node in walk_strings(uihelp, ("uihelp",)) if candidate == path]
            if matches:
                nodes[language] = matches[0]
                values[language] = matches[0].value
        language = next(language for language in LANGUAGES if language in nodes)
        location = ".".join(path)
        records.append(make_record("sakuranouta_demo.pfs", f"system/table/list_windows_{language}.tbl", "uihelp", "", location, values, texts[language], nodes[language]))
        stats["uihelp_records"] += 1

    extra_paths = set()
    for table in tables.values():
        for path, node in walk_strings(table):
            if path[0] != "uihelp" and any(JAPANESE.search(item.value) for item in [node]):
                extra_paths.add(path)
    for path in sorted(extra_paths):
        nodes = {}
        values = {}
        for language in LANGUAGES:
            matches = [node for candidate, node in walk_strings(tables[language]) if candidate == path]
            if matches:
                nodes[language] = matches[0]
                values[language] = matches[0].value
        language = next(language for language in LANGUAGES if language in nodes)
        location = ".".join(path)
        records.append(make_record("sakuranouta_demo.pfs", f"system/table/list_windows_{language}.tbl", "table_extra", "", location, values, texts[language], nodes[language]))
        stats["table_extra_records"] += 1
    return records, stats


def main() -> None:
    existing = {}
    if DATABASE.exists():
        with DATABASE.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                existing[row["id"]] = {name: row[name] for name in ("ru", "status", "notes")}
    manifest = json.loads((BASE / "REPORTS" / "decoded_resources_manifest.json").read_text(encoding="utf-8"))
    records = []
    stats = Counter()
    mismatches = []
    ast_count = 0
    for entry in manifest:
        suffix = Path(entry["name"]).suffix.lower()
        output = BASE / entry["output"]
        if suffix == ".ast":
            text = output.read_bytes().decode("utf-8")
            found, local_stats, local_mismatches = extract_ast(entry["archive"], entry["name"].replace("\\", "/"), text)
            records.extend(found)
            stats.update(local_stats)
            mismatches.extend(local_mismatches)
            ast_count += 1
        elif suffix == ".tbl":
            DataParser(output.read_bytes().decode("utf-8")).parse()
    table_records, table_stats = extract_tables(DECODED / "sakuranouta_demo.pfs")
    records.extend(table_records)
    stats.update(table_stats)
    for entry in manifest:
        if entry["archive"] != "sakuranouta_demo.pfs" or Path(entry["name"]).suffix.lower() not in {".lua", ".iet"}:
            continue
        file = entry["name"].replace("\\", "/")
        text = (BASE / entry["output"]).read_bytes().decode("utf-8")
        for index, node in enumerate((value for value in iter_strings(text) if JAPANESE.search(value.value)), 1):
            location = f"literal[{index}]"
            records.append(make_record(entry["archive"], file, "code_japanese", "", location, {"ja": node.value}, text, node))
            stats["code_japanese_records"] += 1
    for record in records:
        record.setdefault("ja_block", record["ja"])
        record.setdefault("en_block", record["en"])
        if record["id"] in existing:
            record.update(existing[record["id"]])
    ids = [record["id"] for record in records]
    if len(ids) != len(set(ids)):
        duplicates = [item for item, count in Counter(ids).items() if count > 1]
        raise ValueError(f"Duplicate translation IDs: {duplicates[:10]}")
    fields = ["id", "archive", "file", "source_language", "kind", "block", "location", "line", "char_offset", "char_length", "ja", "en", "cn", "tw", "ja_block", "en_block", "ru", "status", "alignment", "notes"]
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with DATABASE.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)
    report = {
        "resources_in_manifest": len(manifest),
        "ast_files_parsed": ast_count,
        "tbl_files_parsed": 10,
        "records": len(records),
        "unique_japanese": len({record["ja"] for record in records if record["ja"]}),
        "by_kind": dict(Counter(record["kind"] for record in records)),
        "by_archive": dict(Counter(record["archive"] for record in records)),
        "statuses": dict(Counter(record["status"] for record in records)),
        "alignment_mismatches": mismatches,
        "rt2_extracted_as_text": sum(record["ja"] == "rt2" for record in records),
        "statistics": dict(stats),
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Parsed {ast_count} AST and 10 TBL; wrote {len(records)} translation records")
    print("By kind:", report["by_kind"])
    print("Alignment mismatches:", len(mismatches))
    print("rt2 extracted as text:", report["rt2_extracted_as_text"])
    print(f"Database: {DATABASE}")
    print(f"Report: {REPORT}")


if __name__ == "__main__":
    main()
