<p align="center">
  <img src="assets/banner.png" alt="Sakura no Uta Demo - Русификатор" width="100%">
</p>

# Sakura no Uta Demo — Русификатор

<p align="center">
  <a href="https://github.com/alalal68-wq/Sakura-no-Uta-Demo-RU/releases/tag/v1.0.0">
    <img src="https://img.shields.io/badge/%D0%A1%D0%BA%D0%B0%D1%87%D0%B0%D1%82%D1%8C-%D1%80%D1%83%D1%81%D0%B8%D1%84%D0%B8%D0%BA%D0%B0%D1%82%D0%BE%D1%80-v1.0.0-2ea44f?style=for-the-badge&logo=github&logoColor=white" alt="Скачать русификатор" height="56">
  </a>
</p>

Неофициальный русский перевод демоверсии визуальной новеллы **Sakura no Uta -To Dance Over the Cherry Blossoms-** (Steam, SteamAppId `5167480`).

Переведён весь сюжетный текст демо, имена и системные надписи. Установка — просто копирование одного файла в папку игры.

## Скриншоты

<p align="center">
  <img src="assets/screenshot_1.png" alt="Скриншот 1" width="49%">
  <img src="assets/screenshot_2.png" alt="Скриншот 2" width="49%">
</p>

## Установка

1. Скачайте архив `Sakura_no_Uta_Demo_RU.zip` на [**странице релиза**](https://github.com/alalal68-wq/Sakura-no-Uta-Demo-RU/releases/tag/v1.0.0) (раздел **Assets**) и распакуйте его.
2. Закройте игру.
3. Откройте папку с игрой: в Steam нажмите на игру правой кнопкой → **Управление** → **Просмотреть локальные файлы**.
   Обычно это `...\steamapps\common\Sakura no Uta -To Dance Over the Cherry Blossoms- Demo`.
4. Скопируйте файл **`sakuranouta_demo.pfs.003`** в эту папку (рядом с `sakuranouta_demo.exe`).
5. Запустите игру. Больше ничего делать не нужно — просто закинули файл в папку, и всё.

### Удаление
Удалите `sakuranouta_demo.pfs.003` из папки игры. Остальные файлы игры патч не изменяет.

### Проверка файла (необязательно)
```powershell
(Get-FileHash "sakuranouta_demo.pfs.003" -Algorithm SHA256).Hash
```
Должно получиться: `8CDE833F30FFC97C1A29737CF5E8513884140DEBE4422EF40884362E64563C53`

## Важно знать

- Работает **только с демоверсией** из Steam. Для полной версии игры потребуется отдельный патч.
- Надписи на картинках интерфейса (кнопки внизу экрана, подсказки) пока остаются английскими.
- После обновления игры Steam может вернуть оригинальные файлы — тогда скопируйте файл заново.
- Перевод может содержать шероховатости. Нашли ошибку или баг — напишите в Discord (ссылка ниже).

## Ссылки

- 🌐 Сайт: https://alalal68-wq.github.io/
- ▶️ YouTube: https://www.youtube.com/@python-v7
- 💬 Discord (вопросы и баги): https://discord.gg/R4hcEfsFQq
- ❤️ Поддержать автора: https://www.donationalerts.com/r/bugcrack1

## Для разработчиков

В папке [`TOOLS/`](TOOLS/) лежат инструменты, которыми собирался патч: чтение архивов PFS, расшифровка скриптов, извлечение и импорт переводов, сборка патча в формате pf8 и его проверка. Требуется Python 3.12+ и `pip install -r requirements.txt`. Подробности — в комментариях к скриптам. В репозитории нет файлов игры и оригинальных текстов.

## Дисклеймер

Неофициальный фанатский проект, не связан с правообладателями и издателем. Все права на игру, её графику и музыку принадлежат их владельцам. Для использования патча необходима легальная копия демоверсии.
