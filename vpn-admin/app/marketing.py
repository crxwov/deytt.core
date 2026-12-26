"""Helpers for Pinterest campaign assets, CSV exports, and tracked links."""

import csv
import io
import re
import secrets
from pathlib import Path
from urllib.parse import urlparse

from app.config import settings

MAX_ROWS = 200
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
TITLE_TEMPLATES = (
    "лучший бот для спокойного интернета",
    "интернет без лишних ограничений",
    "надёжный доступ в один клик",
    "deyttbot — интернет на твоей стороне",
    "как сохранить свободу в сети",
)
DESCRIPTION_TEMPLATES = (
    "спокойный интернет с deyttbot: подключение в Telegram, понятный старт и поддержка. попробуй свой доступ сегодня. #интернет #telegram #deyttbot",
    "нужен стабильный доступ к сайтам и сервисам? deyttbot помогает начать без сложных инструкций. подробности по ссылке. #интернет #онлайн #telegramбот",
    "подключение к интернету через Telegram — быстро, понятно и с поддержкой. узнай, как начать с deyttbot. #deyttbot #цифроваясвобода #telegram",
)


def slugify(value: str, fallback: str = "campaign") -> str:
    value = re.sub(r"[^a-z0-9а-яё]+", "-", str(value).lower()).strip("-")
    return value[:70] or fallback


def public_origin() -> str:
    origin = (settings.marketing_public_base_url or settings.server_url).strip().rstrip("/")
    parsed = urlparse(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("не настроен публичный адрес для Pinterest")
    return origin


def validate_destination(value: str) -> str:
    value = str(value or "https://t.me/deyttbot").strip()
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("ссылка должна начинаться с https://")
    if parsed.netloc.lower() not in {"t.me", "telegram.me"}:
        raise ValueError("разрешена только ссылка на Telegram-бота")
    return value


def has_valid_image_magic(content: bytes, extension: str) -> bool:
    if extension in {".jpg", ".jpeg"}:
        return content.startswith(b"\xff\xd8\xff")
    if extension == ".png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    if extension == ".webp":
        return len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    return False


def validate_upload(filename: str, content_type: str, size: int, head: bytes | None = None) -> str:
    extension = Path(filename or "").suffix.lower()
    if content_type not in ALLOWED_TYPES or extension not in ALLOWED_EXTENSIONS:
        raise ValueError("разрешены только JPG, PNG и WebP")
    if size <= 0 or size > settings.marketing_max_upload_mb * 1024 * 1024:
        raise ValueError(f"размер изображения: до {settings.marketing_max_upload_mb} МБ")
    if head is not None and not has_valid_image_magic(head, extension):
        raise ValueError("файл не похож на корректное изображение JPG, PNG или WebP")
    return extension


def stored_filename(extension: str) -> str:
    return f"{secrets.token_urlsafe(18)}{extension}"


def media_url(campaign_slug: str, stored_name: str) -> str:
    return f"{public_origin()}/marketing/media/{campaign_slug}/{stored_name}"


def tracked_url(campaign_slug: str, asset_slug: str) -> str:
    return f"{public_origin()}/go/{campaign_slug}/{asset_slug}"


def build_csv(rows: list[dict]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output,
        fieldnames=["Title", "Media URL", "Pinterest board", "Description", "Link", "Publish date", "Keywords"],
        lineterminator="\n",
    )
    writer.writeheader()
    for row in rows[:MAX_ROWS]:
        writer.writerow({key: _safe_csv_value(value) for key, value in row.items()})
    return output.getvalue().encode("utf-8-sig")


def _safe_csv_value(value) -> str:
    """Keep spreadsheet formulas inert when user-controlled text enters CSV."""
    text = str(value or "")
    return "'" + text if text[:1] in {"=", "+", "-", "@"} else text


def generated_copy(index: int, prefix: str = "") -> tuple[str, str, str]:
    lead = f"{prefix.strip()} — " if prefix.strip() else ""
    title = f"{lead}{TITLE_TEMPLATES[index % len(TITLE_TEMPLATES)]} · pin {index + 1}"[:100]
    description = DESCRIPTION_TEMPLATES[index % len(DESCRIPTION_TEMPLATES)][:500]
    keywords = "интернет, telegram, deyttbot, безопасность, онлайн"
    return title, description, keywords
