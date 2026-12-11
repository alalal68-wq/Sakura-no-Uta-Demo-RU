"""Disassemble only functions referencing selected Artemis resource strings."""
from pathlib import Path
import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64
from capstone.x86 import X86_OP_MEM, X86_REG_RIP, X86_OP_IMM

ROOT = Path(r"D:\SteamLibrary\steamapps\common\Sakura no Uta -To Dance Over the Cherry Blossoms- Demo")
OUT = Path(__file__).resolve().parents[1] / "REPORTS"
path = ROOT / "sakuranouta_demo.exe"
data = path.read_bytes()
pe = pefile.PE(data=data, fast_load=False)
base = pe.OPTIONAL_HEADER.ImageBase
md = Cs(CS_ARCH_X86, CS_MODE_64)
md.detail = True
terms = [b"system.ini", b"script.ini", b"root.pfs", b"iarsys", b"loadall.dll", b"s.engineversion", b".ast", b".asb", b"incompatible version"]
lines = []
for term in terms:
    start = 0
    while True:
        pos = data.find(term, start)
        if pos < 0:
            break
        start = pos + 1
        try:
            rva = pe.get_rva_from_offset(pos)
        except pefile.PEFormatError:
            continue
        address = rva
        for displacement in range(-16, 17):
            candidate = address + displacement
            lines.append(f"\n=== {term!r} file+0x{pos:X} VA=0x{address:X}; refs to 0x{candidate:X} ===")
            # Find RIP-relative direct references. Scan only executable sections.
            for section in pe.sections:
                if not section.IMAGE_SCN_MEM_EXECUTE:
                    continue
                code = section.get_data()
                section_va = section.VirtualAddress
                for insn in md.disasm(code, section_va):
                    found = False
                    for operand in insn.operands:
                        if operand.type == X86_OP_MEM and operand.mem.base == X86_REG_RIP:
                            target = insn.address + insn.size + operand.mem.disp
                            if target == candidate:
                                found = True
                        elif operand.type == X86_OP_IMM and operand.imm == candidate:
                            found = True
                    if found:
                        lines.append(f"REF 0x{insn.address:X}: {insn.mnemonic} {insn.op_str}")
                        function_start = section_va + max(0, insn.address - section_va - 512)
                        function_bytes = pe.get_data(function_start, 1536)
                        lines.append(f"-- surrounding disassembly at 0x{function_start:X} --")
                        for i in md.disasm(function_bytes, function_start):
                            lines.append(f"0x{i.address:X}: {i.mnemonic:8} {i.op_str}")
                            if i.address > insn.address + 768:
                                break
(OUT / "resource_disassembly.txt").write_text("\n".join(lines), encoding="utf-8")
print(f"Wrote {OUT / 'resource_disassembly.txt'} with {len(lines)} lines")
