"""List PE exports for the game's module support library."""
import json
from pathlib import Path
import pefile

path = Path(r"D:\SteamLibrary\steamapps\common\Sakura no Uta -To Dance Over the Cherry Blossoms- Demo\iarsys64.dll")
pe = pefile.PE(str(path))
exports = []
if hasattr(pe, "DIRECTORY_ENTRY_EXPORT"):
    for e in pe.DIRECTORY_ENTRY_EXPORT.symbols:
        exports.append({"ordinal": e.ordinal, "name": e.name.decode("utf-8", "replace") if e.name else None, "rva": e.address})
print(json.dumps(exports, ensure_ascii=False, indent=2))
(Path(__file__).resolve().parents[1] / "REPORTS" / "iarsys_exports.json").write_text(json.dumps(exports, ensure_ascii=False, indent=2), encoding="utf-8")
