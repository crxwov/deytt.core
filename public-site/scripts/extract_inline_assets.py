#!/usr/bin/env python3
"""Извлечение инлайн <style>/<script> из HTML-страниц public-site во внешние ассеты.

- Содержимое блоков переносится в public-site/assets/<page>.<n>.<ext> байт-в-байт.
- Идентичные блоки на разных страницах переиспользуют один файл (дедупликация).
- JSON-LD (type="application/ld+json") остаётся инлайн — это данные, не код.
- Скрипт идемпотентен: повторный запуск ничего не меняет (ассеты уже внешние).

Использование: python scripts/extract_inline_assets.py
Проверка: python scripts/extract_inline_assets.py --check-rebuild
  (восстанавливает HTML из ассетов и сверяет с оригиналом байт-в-байт)
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
PAGES = ["index.html", "tg/index.html", "info/index.html", "tariffs/index.html"]

# Блок: <style ...>…</style> или <script ...>…</script>.
BLOCK_RE = re.compile(r"<(style|script)\b([^>]*)>(.*?)</\1>", re.DOTALL | re.IGNORECASE)

# Кэш содержимого -> имя файла ассета (дедупликация).
content_cache: dict[str, str] = {}
# Имена файлов, созданных в этом прогоне, для отчёта.
created: list[str] = []


def page_name(html_rel: str) -> str:
    """Имя страницы: index.html -> home, tg/index.html -> tg."""
    if html_rel == "index.html":
        return "home"
    return html_rel.split("/")[0]


def pick_name(page: str, idx: int, ext: str, body: str) -> str:
    digest = hashlib.sha1(body.encode("utf-8")).hexdigest()[:10]
    return f"{page}.{idx}.{digest}.{ext}"


def replace_block(m, page: str, idx: list[int], prefix: str) -> str:
    kind, attrs, body = m.group(1), m.group(2), m.group(3)
    if kind == "script" and "application/ld+json" in attrs:
        return m.group(0)  # JSON-LD оставляем инлайн
    if re.search(r"\bsrc\s*=", attrs):
        return m.group(0)  # уже внешний
    ext = "css" if kind == "style" else "js"
    idx[0] += 1
    name = pick_name(page, idx[0], ext, body)
    # Дедупликация по содержимому.
    existing = content_cache.get(body)
    if existing:
        filename = existing
    else:
        filename = name
        content_cache[body] = filename
        (ASSETS / filename).write_text(body, encoding="utf-8")
        created.append(filename)
    href = f"{prefix}assets/{filename}"
    if kind == "style":
        return f'<link rel="stylesheet" href="{href}">'
    attrs = (" " + attrs.strip()) if attrs.strip() else ""
    return f'<script{attrs} src="{href}"></script>'


def process(html_rel: str) -> None:
    page = page_name(html_rel)
    path = ROOT / html_rel
    text = path.read_text(encoding="utf-8")
    prefix = "./" if html_rel == "index.html" else "../"
    idx = [0]

    def m(match):
        return replace_block(match, page, idx, prefix)

    new_text = BLOCK_RE.sub(m, text)
    if new_text != text:
        path.write_text(new_text, encoding="utf-8")
        print(f"  {html_rel}: вынесено {idx[0]} блок(ов)")
    else:
        print(f"  {html_rel}: без изменений")


def rebuild_and_compare() -> bool:
    """Восстанавливает исходные HTML из ассетов и сверяет с бэкапом /tmp/pubsite_backup."""
    BACKUP = Path("/tmp/pubsite_backup")
    EXTRACTED_RE = re.compile(r"/?assets/[a-z0-9_]+\.\d+\.[0-9a-f]{10}\.(?:css|js)(?:\?[^\"]*)?$")
    LINK_RE = re.compile(r'<link rel="stylesheet" href="([^"]+)">')
    SCRIPT_RE = re.compile(r"<script\b([^>]*)>\s*</script>")
    ok = True
    for rel in PAGES:
        current = (ROOT / rel).read_text(encoding="utf-8")

        def css_sub(m):
            url = m.group(1)
            if not EXTRACTED_RE.search(url):
                return m.group(0)
            asset = ROOT / url.split("?", 1)[0].replace("../", "").replace("./", "")
            return f"<style>{asset.read_text(encoding='utf-8')}</style>"

        def js_sub(m):
            attrs = m.group(1)
            src = re.search(r'src="([^"]+)"', attrs)
            if not src or not EXTRACTED_RE.search(src.group(1)):
                return m.group(0)
            asset = ROOT / src.group(1).split("?", 1)[0].replace("../", "").replace("./", "")
            body = asset.read_text(encoding="utf-8")
            attrs = attrs.replace(src.group(0), "").strip()
            attrs = f" {attrs}" if attrs else ""
            return f"<script{attrs}>{body}</script>"

        rebuilt = LINK_RE.sub(css_sub, current)
        rebuilt = SCRIPT_RE.sub(js_sub, rebuilt)
        orig = (BACKUP / rel).read_text(encoding="utf-8")
        if rebuilt != orig:
            ok = False
            print(f"  ! {rel}: НЕ совпадает (rebuilt={len(rebuilt)}, backup={len(orig)})")
    return ok


def main() -> bool:
    if "--check-rebuild" in sys.argv:
        print("Проверка восстановления из ассетов против бэкапа…")
        return rebuild_and_compare()
    print("Извлечение инлайн-блоков…")
    ASSETS.mkdir(exist_ok=True)
    for p in PAGES:
        process(p)
    print(f"Создано файлов: {len(created)}")
    return True


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
