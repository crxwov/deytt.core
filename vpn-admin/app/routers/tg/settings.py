"""Настройки кабинета: язык и тема сообщений бота (POST /api/tg/settings)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.database import db

from .common import ALLOWED_LANGS, _err
from .session import _require_tg_id
from .models import SettingsBody

ALLOWED_THEMES = ("theme1", "theme2", "theme3")


def register(router: APIRouter):
    @router.post("/api/tg/settings")
    async def tg_settings(body: SettingsBody, r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        lang = (body.lang or "").strip().lower() or None
        theme = (body.theme or "").strip().lower() or None
        if lang is None and theme is None:
            return _err(400, "empty_settings")
        if lang is not None and lang not in ALLOWED_LANGS:
            return _err(400, "bad_lang")
        if theme is not None and theme not in ALLOWED_THEMES:
            return _err(400, "bad_theme")
        async with db._pool.acquire() as conn:
            updates = []
            values = [tg_id]
            if lang is not None:
                updates.append(f"lang=${len(values) + 1}")
                values.append(lang)
            if theme is not None:
                updates.append(f"ui_theme=${len(values) + 1}")
                values.append(theme)
            updated = await conn.fetchval(
                f"UPDATE tg_users SET {', '.join(updates)} WHERE tg_id=$1 RETURNING tg_id",
                *values,
            )
        if not updated:
            return _err(404, "not_registered")
        return {"ok": True, **({"lang": lang} if lang is not None else {}),
                **({"theme": theme} if theme is not None else {})}
