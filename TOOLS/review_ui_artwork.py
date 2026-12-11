"""Generate native-size, contrasting-background evidence for offline UI review."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parents[1]
FONT = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 12)
BACKGROUNDS = ((24, 24, 24, 255), (232, 232, 232, 255))


def composite(image, background):
    return Image.alpha_composite(Image.new("RGBA", image.size, background), image).convert("RGB")


def main():
    manifest = json.loads((BASE / "TRANSLATION/UI/manifest.json").read_text(encoding="utf-8"))
    output = BASE / "REPORTS/UI_VISUAL_REVIEW"
    output.mkdir(exist_ok=True)
    large = {"pc/en/conf/btn.png", "pc/en/mw/dialog.png", "pc/en/mw/mw_help.png"}
    small = [r for r in manifest["resources"] if r["name"] not in large]
    groups = [small[i:i + 8] for i in range(0, len(small), 8)]
    groups.extend([[r] for r in manifest["resources"] if r["name"] in large])
    catalog = []
    for number, group in enumerate(groups, 1):
        width = max(r["width"] for r in group)
        height = sum(r["height"] + 27 for r in group) + 24
        sheet = Image.new("RGB", (width * 3 + 16, height), (80, 80, 80))
        draw = ImageDraw.Draw(sheet)
        for col, title in enumerate(("Original / dark", "Russian / dark", "Russian / light")):
            draw.text((8 + col * width, 2), title, font=FONT, fill="white")
        y = 24
        for entry in group:
            draw.text((8, y), entry["name"], font=FONT, fill="white")
            original = Image.open(BASE / entry["source"]).convert("RGBA")
            translated = Image.open(BASE / entry["output"]).convert("RGBA")
            for col, (image, bg) in enumerate(((original, BACKGROUNDS[0]), (translated, BACKGROUNDS[0]), (translated, BACKGROUNDS[1]))):
                sheet.paste(composite(image, bg), (8 + col * width, y + 23))
            y += entry["height"] + 27
        target = output / f"page_{number:02d}.png"
        sheet.save(target)
        catalog.append({"file": str(target.relative_to(BASE)), "resources": [r["name"] for r in group]})
    (output / "index.json").write_text(json.dumps(catalog, indent=2), encoding="utf-8")
    print(f"Generated {len(catalog)} native-scale comparison pages")


if __name__ == "__main__":
    main()
