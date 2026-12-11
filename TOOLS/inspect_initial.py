"""Read-only, bounded PE and archive-header reconnaissance for the installed demo."""
from __future__ import annotations

import hashlib
import json
import re
import struct
import sys
from pathlib import Path

ROOT = Path(r"D:\SteamLibrary\steamapps\common\Sakura no Uta -To Dance Over the Cherry Blossoms- Demo")
OUT = Path(__file__).resolve().parents[1] / "REPORTS"
MACHINE = {0x14C: "x86", 0x8664: "x64", 0xAA64: "ARM64"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def cstr(data: bytes) -> str:
    return data.split(b"\0", 1)[0].decode("ascii", "replace")


def pe_info(path: Path) -> dict:
    # PE metadata and section headers only; never map the full file into RAM.
    with path.open("rb") as f:
        dos = f.read(64)
        if dos[:2] != b"MZ":
            raise ValueError(f"Not an MZ executable: {path}")
        pe_offset = struct.unpack_from("<I", dos, 0x3C)[0]
        f.seek(pe_offset)
        if f.read(4) != b"PE\0\0":
            raise ValueError(f"Not a PE executable: {path}")
        coff = f.read(20)
        machine, nsections, timestamp, _, _, optional_size, characteristics = struct.unpack("<HHIIIHH", coff)
        optional = f.read(optional_size)
        magic = struct.unpack_from("<H", optional)[0]
        pe32plus = magic == 0x20B
        directory_offset = 112 if pe32plus else 96
        directories = []
        for i in range(16):
            rva, size = struct.unpack_from("<II", optional, directory_offset + i * 8)
            if rva or size:
                directories.append({"index": i, "rva": rva, "size": size})
        sections = []
        for _ in range(nsections):
            raw = f.read(40)
            sections.append({
                "name": cstr(raw[:8]), "virtual_size": struct.unpack_from("<I", raw, 8)[0],
                "virtual_address": struct.unpack_from("<I", raw, 12)[0],
                "raw_size": struct.unpack_from("<I", raw, 16)[0],
                "raw_offset": struct.unpack_from("<I", raw, 20)[0],
                "characteristics": f"0x{struct.unpack_from('<I', raw, 36)[0]:08X}",
            })

        def rva_to_offset(rva: int) -> int | None:
            for s in sections:
                if s["virtual_address"] <= rva < s["virtual_address"] + max(s["virtual_size"], s["raw_size"]):
                    return s["raw_offset"] + rva - s["virtual_address"]
            return None

        imports = {}
        import_dir = next((d for d in directories if d["index"] == 1), None)
        if import_dir:
            pos = rva_to_offset(import_dir["rva"])
            for _ in range(256):
                if pos is None:
                    break
                f.seek(pos)
                descriptor = f.read(20)
                if len(descriptor) != 20 or descriptor == b"\0" * 20:
                    break
                original_first_thunk, _, _, name_rva, first_thunk = struct.unpack("<IIIII", descriptor)
                name_offset = rva_to_offset(name_rva)
                if name_offset is None:
                    break
                f.seek(name_offset)
                dll = cstr(f.read(260))
                thunk_rva = original_first_thunk or first_thunk
                thunk_offset = rva_to_offset(thunk_rva)
                functions = []
                thunk_size = 8 if pe32plus else 4
                fmt = "<Q" if pe32plus else "<I"
                ordinal_flag = 1 << (63 if pe32plus else 31)
                for index in range(4096):
                    if thunk_offset is None:
                        break
                    f.seek(thunk_offset + index * thunk_size)
                    value_raw = f.read(thunk_size)
                    if len(value_raw) != thunk_size:
                        break
                    value = struct.unpack(fmt, value_raw)[0]
                    if value == 0:
                        break
                    if value & ordinal_flag:
                        functions.append(f"ordinal:{value & 0xFFFF}")
                    else:
                        hint_offset = rva_to_offset(value & 0x7FFFFFFF)
                        if hint_offset is None:
                            functions.append("<unresolved>")
                        else:
                            f.seek(hint_offset + 2)
                            functions.append(cstr(f.read(512)))
                imports[dll] = functions
                pos += 20
    return {
        "path": str(path), "size": path.stat().st_size, "sha256": sha256(path),
        "machine": MACHINE.get(machine, f"0x{machine:04X}"),
        "pe_format": "PE32+" if pe32plus else "PE32", "timestamp": timestamp,
        "characteristics": f"0x{characteristics:04X}", "sections": sections,
        "data_directories": directories, "imports": imports,
    }


def strings(path: Path) -> dict:
    # Input DLLs and EXE here total under 10 MiB; read one file at a time.
    data = path.read_bytes()
    patterns = re.compile(rb"(?i)(artemis|iarsys|pfs\.|\.pfs|\.ast|\.txt|\.csv|\.json|\.lua|\.dll|shift.?jis|utf.?8|utf.?16|english|chinese|japanese|language|locale|font|direct3d|d3d11|dxgi|steam)")
    found = set()
    for match in patterns.finditer(data):
        start = data.rfind(b"\0", max(0, match.start() - 160), match.start()) + 1
        end = data.find(b"\0", match.end(), min(len(data), match.end() + 260))
        end = len(data) if end < 0 else end
        raw = data[start:end]
        if len(raw) <= 420 and all(b in (9,) or 32 <= b < 127 for b in raw):
            found.add(raw.decode("ascii"))
    wide_found = set()
    for match in re.finditer(rb"(?:[\x20-\x7e]\x00){4,}", data):
        value = match.group().decode("utf-16le")
        if re.search(r"(?i)artemis|iarsys|pfs|\.ast|\.txt|\.csv|\.json|shift|utf|english|chinese|japanese|language|locale|font|direct3d|d3d11|dxgi|steam", value):
            wide_found.add(value)
    return {"ascii": sorted(found), "utf16le": sorted(wide_found)}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    report = {"root": [], "movie": [], "pe": [], "strings": {}, "archive_headers": []}
    for p in sorted(ROOT.iterdir()):
        report["root"].append({"name": p.name, "is_dir": p.is_dir(), "size": p.stat().st_size})
    for p in sorted((ROOT / "movie").iterdir()):
        report["movie"].append({"name": p.name, "size": p.stat().st_size})
    for name in ("sakuranouta_demo.exe", "iarsys64.dll", "d3dcompiler_47.dll"):
        path = ROOT / name
        report["pe"].append(pe_info(path))
        report["strings"][name] = strings(path)
    for path in sorted(ROOT.glob("*.pfs*")):
        with path.open("rb") as f:
            head = f.read(128)
        report["archive_headers"].append({"name": path.name, "size": path.stat().st_size, "first_128_bytes_hex": head.hex()})
    (OUT / "initial_recon.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for pe in report["pe"]:
        print(f"{Path(pe['path']).name}: {pe['machine']}, {pe['pe_format']}, imports={list(pe['imports'])}")
        print("  sections:", ", ".join(s["name"] for s in pe["sections"]))
    for archive in report["archive_headers"]:
        print(f"{archive['name']}: {archive['first_128_bytes_hex'][:64]}")
    print(f"Report: {OUT / 'initial_recon.json'}")


if __name__ == "__main__":
    sys.exit(main())
