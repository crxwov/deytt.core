"""Профиль текущего пользователя (GET /api/tg/me)."""

from __future__ import annotations

from collections import OrderedDict
from time import monotonic
from urllib.parse import quote

import aiohttp
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.config import settings
from app.database import db
from .common import BOT_USERNAME, _err
from .profile import _profile_response
from .session import _require_tg_id, _fetch_login_user

MAX_AVATAR_BYTES = 2_000_000
AVATAR_CACHE_SIZE = 32
AVATAR_CACHE_TTL = 3600


def _avatar_media_type(content: bytes) -> str | None:
    """Telegram may send octet-stream: recognize raster signatures, never trust its MIME."""
    if content.startswith(b"\xff\xd8\xff") and content.endswith(b"\xff\xd9"):
        return "image/jpeg"
    if len(content) >= 24 and content.startswith(b"\x89PNG\r\n\x1a\n") and content[12:16] == b"IHDR":
        return "image/png"
    if len(content) >= 13 and content[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if len(content) >= 16 and content[:4] == b"RIFF" and content[8:12] == b"WEBP" and content[12:16] in (b"VP8 ", b"VP8L", b"VP8X"):
        return "image/webp"
    return None


def register(router: APIRouter):
    # shortcut: per-process cache, use shared storage if the avatar route gets multiple replicas.
    avatars: OrderedDict[int, tuple[float, Response]] = OrderedDict()

    @router.get("/api/tg/me")
    async def tg_me(r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        async with db._pool.acquire() as conn:
            user = await _fetch_login_user(tg_id, conn=conn)
            if user is None:
                return _err(404, "not_registered", bot=f"https://t.me/{BOT_USERNAME}")
            return JSONResponse(await _profile_response(user, conn=conn))

    @router.get("/api/tg/me/avatar")
    async def tg_avatar(r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error

        cached = avatars.pop(tg_id, None)
        if cached and monotonic() < cached[0]:
            avatars[tg_id] = cached
            return cached[1]

        avatar = await fetch_avatar(tg_id)
        if avatar.status_code == 200:
            avatars[tg_id] = (monotonic() + AVATAR_CACHE_TTL, avatar)
            if len(avatars) > AVATAR_CACHE_SIZE:
                avatars.popitem(last=False)
        return avatar

    async def fetch_avatar(tg_id: int) -> Response:
        if not settings.bot_token:
            return Response(status_code=204)

        timeout = aiohttp.ClientTimeout(total=8)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    f"https://api.telegram.org/bot{settings.bot_token}/getUserProfilePhotos",
                    json={"user_id": tg_id, "limit": 1},
                ) as response:
                    data = await response.json(content_type=None)
                if not isinstance(data, dict) or not data.get("ok"):
                    return Response(status_code=204)
                photo_sets = (data.get("result") or {}).get("photos") or []
                if photo_sets and photo_sets[0]:
                    photo = max(photo_sets[0], key=lambda item: int(item.get("file_size") or 0))
                    file_id = photo.get("file_id")
                else:
                    # Telegram can hide the profile album while exposing the public chat photo.
                    # Ask for the authenticated user's chat only; never accept a client-supplied ID.
                    async with session.post(
                        f"https://api.telegram.org/bot{settings.bot_token}/getChat",
                        json={"chat_id": tg_id},
                    ) as response:
                        chat_data = await response.json(content_type=None)
                    if not isinstance(chat_data, dict) or not chat_data.get("ok"):
                        return Response(status_code=204)
                    chat_photo = (chat_data.get("result") or {}).get("photo") or {}
                    file_id = chat_photo.get("big_file_id") or chat_photo.get("small_file_id")
                if not file_id:
                    return Response(status_code=204)

                async with session.post(
                    f"https://api.telegram.org/bot{settings.bot_token}/getFile",
                    json={"file_id": file_id},
                ) as response:
                    file_data = await response.json(content_type=None)
                if not isinstance(file_data, dict) or not file_data.get("ok"):
                    return Response(status_code=204)
                file_info = file_data.get("result") or {}
                file_path = str(file_info.get("file_path") or "")
                if (
                    not file_path
                    or file_path.startswith("/")
                    or ".." in file_path.split("/")
                    or int(file_info.get("file_size") or 0) > MAX_AVATAR_BYTES
                ):
                    return Response(status_code=204)

                file_url = (
                    f"https://api.telegram.org/file/bot{settings.bot_token}/"
                    f"{quote(file_path, safe='/')}"
                )
                async with session.get(file_url) as response:
                    if response.status != 200:
                        return Response(status_code=204)
                    chunks = bytearray()
                    while True:
                        chunk = await response.content.read(min(64 * 1024, MAX_AVATAR_BYTES + 1 - len(chunks)))
                        if not chunk:
                            break
                        chunks.extend(chunk)
                        if len(chunks) > MAX_AVATAR_BYTES:
                            return Response(status_code=204)
                    content = bytes(chunks)
                    media_type = _avatar_media_type(content)
                    if media_type is None:
                        return Response(status_code=204)
        except (aiohttp.ClientError, TimeoutError, ValueError, TypeError):
            return Response(status_code=204)

        return Response(
            content=content,
            media_type=media_type,
            headers={"Cache-Control": "private, max-age=600", "X-Content-Type-Options": "nosniff"},
        )
