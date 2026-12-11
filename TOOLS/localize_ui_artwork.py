"""Render Russian UI labels into copies; preserve dimensions, icons and clip layout."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parents[1]
FONT = Path("C:/Windows/Fonts/segoeuib.ttf")
SERIF = Path("C:/Windows/Fonts/georgiab.ttf")
OUTPUT = BASE / "TRANSLATION/UI/resources"
MANIFEST = BASE / "TRANSLATION/UI/manifest.json"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def erase_isolated_label(image, box):
    # These hand-mapped rectangles contain lettering/shadows, not panel artwork.
    # Refuse opaque backgrounds: those require a clean background donor instead.
    region = image.crop(box)
    alpha = region.getchannel("A")
    histogram = alpha.histogram()
    count = region.width * region.height
    if histogram[0] < count * 0.05:
        raise ValueError(f"Label rectangle is not isolated transparent lettering: {box}")
    affected = count - histogram[0]
    # Keep hidden source RGB and every pixel outside the label rectangle intact.
    region.putalpha(Image.new("L", region.size))
    image.paste(region, box)
    return {"method": "MANUALLY_MAPPED_ISOLATED_ALPHA", "removed_alpha_pixels": affected,
            "transparent_source_pixels": histogram[0]}


def paint(image, box, text, size, color, *, serif=False, clear=True, shadow=True):
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= image.width and 0 <= y0 < y1 <= image.height):
        raise ValueError(f"Out-of-image label rectangle: {box}")
    scale = 4
    width, height = x1 - x0, y1 - y0
    layer = Image.new("RGBA", (width * scale, height * scale))
    draw = ImageDraw.Draw(layer)
    for pixels in range(size * scale, 4 * scale - 1, -1):
        font = ImageFont.truetype(str(SERIF if serif else FONT), pixels)
        bounds = draw.multiline_textbbox((0, 0), text, font=font, spacing=2 * scale, stroke_width=scale if shadow else 0)
        tw, th = bounds[2] - bounds[0], bounds[3] - bounds[1]
        if tw <= (width - 4) * scale and th <= (height - 4) * scale:
            break
    else:
        raise ValueError(f"Label does not fit: {text!r}")
    point = ((width * scale - tw) / 2 - bounds[0], (height * scale - th) / 2 - bounds[1])
    draw.multiline_text(point, text, font=font, fill=color, spacing=2 * scale, align="center",
                        stroke_width=scale if shadow else 0, stroke_fill=(40, 35, 32, color[3]))
    layer = layer.resize((width, height), Image.Resampling.LANCZOS)
    removal = erase_isolated_label(image, box) if clear else {"method": "RESTORED_DOCUMENTED_BACKGROUND"}
    image.alpha_composite(layer, (x0, y0))
    return {"box": list(box), "ru": text, "font": "Georgia Bold" if serif else "Segoe UI Bold",
            "font_size": pixels / scale, "background": removal}


def main():
    inventory_path = BASE / "REPORTS/ui_asset_inventory.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    sources = {r["name"]: r for r in inventory["resources"]}
    assets = []

    def start(name):
        entry = sources["pc/en/" + name + ".png"]
        source = BASE / entry["output"]
        if sha(source) != entry["sha256"]:
            raise ValueError(f"Source hash mismatch: {source}")
        return entry, Image.open(source).convert("RGBA"), []

    def finish(entry, image, regions):
        target = OUTPUT / entry["name"]
        target.parent.mkdir(parents=True, exist_ok=True)
        image.save(target)
        assets.append({"name": entry["name"], "source_archive": entry["archive"], "source": entry["output"],
                       "source_sha256": entry["sha256"], "output": str(target.relative_to(BASE)), "sha256": sha(target),
                       "width": image.width, "height": image.height, "mode": "RGBA", "regions": regions,
                       "review_status": "PENDING_VISUAL_REVIEW", "runtime_status": "NOT_TESTED"})

    labels = {"save": "СОХР.", "load": "ЗАГР.", "qsave": "БЫСТР.\nСОХР.", "qload": "БЫСТР.\nЗАГР.",
              "auto": "АВТО", "skip": "ПРОПУСК", "selback": "ПРЕД.\nВЫБОР", "selnext": "СЛЕД.\nВЫБОР",
              "config": "НАСТР.", "voice": "ПОВТОР\nГОЛОСА", "close": "СКРЫТЬ\nОКНО"}
    for prefix in ("bt_", "tb_"):
        for key, label in labels.items():
            entry, image, regions = start("mw/" + prefix + key)
            states = 4 if prefix == "bt_" and key == "voice" else 3
            step = image.height // states
            large = prefix == "tb_"
            left = ({"qsave": 70, "qload": 68}.get(key, 64) if large else 43)
            text_height = min(step - 14, 70 if large else 33)
            for state in range(states):
                box = (left, state * step, image.width, state * step + text_height)
                if state == 1:
                    color = (255, 255, 255, 255)
                elif state == states - 1:
                    color = (153, 153, 153, 130)
                else:
                    color = (205, 201, 191, 255)
                regions.append(paint(image, box, label, 15 if large else 10, color))
            finish(entry, image, regions)

    for key, label in {"start": "Начать", "continue": "Продолжить", "load": "Загрузить", "config": "Настройки", "exit": "Выход",
                       "extra03": "Музыка", "extra_exit": "Назад"}.items():
        entry, image, regions = start("title/bt_" + key)
        step = image.height // 3
        for state in range(3):
            color = (255, 255, 255, 255) if state == 1 else (215, 200, 177, 255)
            regions.append(paint(image, (0, step * state, image.width, step * state + step - 10), label, 26, color, serif=True))
        finish(entry, image, regions)

    for key, (label, states, left) in {
        "save": ("Сохранить", 3, 34), "load": ("Загрузить", 3, 34), "ret": ("Закрыть меню", 3, 37),
        "title": ("В главное меню", 3, 35), "exit": ("Выйти", 2, 34), "del": ("Удалить", 2, 34),
        "move": ("Перенести", 2, 33),
    }.items():
        entry, image, regions = start("save/bt_" + key)
        step = image.height // states
        text_height = step - (2 if key in {"save", "load"} else 12)
        for state in range(states):
            color = (255, 255, 255, 255) if state == 1 else (221, 213, 194, 255)
            if state == 2 and key in {"ret", "title"}:
                color = (153, 153, 153, 130)
            regions.append(paint(image, (left, state * step, image.width, state * step + text_height), label, 20, color))
        finish(entry, image, regions)

    for key, label in {"yes": "ПРИНЯТЬ", "ok": "ПРИНЯТЬ", "no": "ОТМЕНА"}.items():
        entry, image, regions = start("mw/bt_" + key)
        step = image.height // 2
        for state in range(2):
            regions.append(paint(image, (43, state * step, image.width, state * step + step - 11), label, 23, (255, 255, 255, 255)))
        finish(entry, image, regions)

    entry, image, regions = start("mw/bt_check")
    for state in range(4):
        regions.append(paint(image, (184, state * 27, image.width, state * 27 + 25), "Больше не спрашивать", 14, (255, 255, 255, 255)))
    finish(entry, image, regions)

    entry, image, regions = start("mw/mw_help")
    # The first tooltip has clean side margins and a constant white centre.
    # Reuse its RGBA scanlines, retaining translucency rather than painting a panel.
    help_source = image.copy()
    for index, text in enumerate(("Открыть меню сохранения", "Открыть меню загрузки", "Быстро сохранить игру", "Загрузить быстрое сохранение",
                                "Автоматическое чтение", "Пропуск текста", "К предыдущему выбору", "К следующему выбору",
                                "Открыть настройки", "Повторить последнюю реплику", "Скрыть интерфейс", "Закрепить / открепить меню")):
        box = (20, index * 47 + 5, 294, index * 47 + 28)
        for y in range(5, 28):
            for x in range(20, 294):
                donor_x = 35 if 60 <= x <= 252 else x
                image.putpixel((x, index * 47 + y), help_source.getpixel((donor_x, y)))
        region = paint(image, box, text, 15, (48, 43, 40, 255), clear=False, shadow=False)
        region["background"].update({"donor": "first_tooltip_clean_margins", "centre_donor_x": 35,
                                     "donor_rows": [5, 28], "centre_columns": [60, 253]})
        regions.append(region)
    finish(entry, image, regions)

    entry, image, regions = start("mw/dialog")
    for index, text in enumerate(("Создать быстрое сохранение?", "Загрузить быстрое сохранение?", "Выйти из игры?", "Сохранить игру?",
                                "Скопировать сохранение?", "Удалить сохранение?", "Поменять сохранения местами?", "Вернуться в главное меню?",
                                "Вернуться к этой реплике?", "Загрузить сохранение?", "Перейти к следующему выбору?", "Перезаписать сохранение?",
                                "Восстановить настройки по умолчанию?", "Вернуться к предыдущему выбору?")):
        # The unmodified dialog.ipt selects 65-pixel rows at a 67-pixel stride.
        regions.append(paint(image, (0, index * 67, image.width, index * 67 + 65), text, 25, (255, 255, 255, 255), shadow=False))
    finish(entry, image, regions)

    entry, image, regions = start("conf/btn")
    for col, label in enumerate(("Экран", "Текст", "Звук", "Подтверждения")):
        for state in range(3):
            color = (255, 255, 0, 255) if state == 1 else (255, 255, 255, 255) if state == 0 else (50, 45, 42, 255)
            regions.append(paint(image, (224 * col + 42, 48 * state + 1, 224 * (col + 1) - 5, 48 * state + 40), label, 23, color, shadow=state != 2))
    for col, label in enumerate(("Закрыть меню", "В главное меню", "Сброс настроек", "Выйти из игры")):
        for state in range(3):
            color = (153, 153, 153, 130) if state == 2 else (255, 255, 255, 255)
            regions.append(paint(image, (224 * col + 42, 144 + 64 * state + 1, 224 * (col + 1) - 5, 144 + 64 * state + 43), label, 21, color))
    for box, label in [((627, 341, 684, 364), "ВЫКЛ."), ((707, 341, 764, 364), "ВЫКЛ."),
                       ((789, 341, 844, 364), "ВЫКЛ."), ((867, 341, 923, 364), "ВЫКЛ."),
                       ((610, 373, 658, 396), "ТЕСТ"), ((610, 405, 658, 428), "ТЕСТ")]:
        regions.append(paint(image, box, label, 15, (255, 255, 255, 255)))
    finish(entry, image, regions)

    for key, label in (("auto", "АВТО"), ("skip", "ПРОПУСК")):
        entry, image, regions = start("mw/" + key)
        regions.append(paint(image, (68, 0, image.width, image.height - 4), label, 17, (255, 255, 255, 255)))
        finish(entry, image, regions)

    entry, image, regions = start("mw/select_bg")
    regions.append(paint(image, (0, 50, image.width, image.height), "Выберите вариант", 28, (255, 255, 255, 255)))
    finish(entry, image, regions)

    entry, image, regions = start("game/lang/bt_en")
    for state in range(3):
        color = (255, 255, 255, 255)
        regions.append(paint(image, (49, state * 51, image.width, state * 51 + 43), "Русский", 25, color))
        # EN remains the engine's existing branch code; do not alter its icon/hitbox.
    finish(entry, image, regions)

    result = {"schema": 1, "source_inventory_sha256": sha(inventory_path),
              "generator": "TOOLS/localize_ui_artwork.py", "font_sha256": {FONT.name: sha(FONT), SERIF.name: sha(SERIF)},
              "runtime_status": "NOT_TESTED", "resources": sorted(assets, key=lambda r: r["name"])}
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    columns, cell_w, cell_h = 8, 200, 200
    sheet = Image.new("RGB", (columns * cell_w, ((len(assets) + columns - 1) // columns) * cell_h), (70, 70, 70))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(str(FONT), 11)
    for index, entry in enumerate(assets):
        x, y = index % columns * cell_w, index // columns * cell_h
        draw.text((x + 3, y + 2), entry["name"].removeprefix("pc/en/"), font=font, fill="white")
        im = Image.open(BASE / entry["output"]).convert("RGBA")
        im.thumbnail((194, 176))
        sheet.paste(im, (x + 3, y + 22), im)
    sheet.save(BASE / "REPORTS/ui_russian_contact_sheet.png")
    print(f"Rendered {len(assets)} assets; visual review required before packaging")


if __name__ == "__main__":
    main()
