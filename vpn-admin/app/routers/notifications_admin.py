"""Owner-only Telegram notice workflow."""

import asyncio
import hashlib
import json
import secrets
import time

import aiohttp
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.database import db
from app.logging_config import get_logger
from app.routers._shared.admin import _admin_api_guard, _admin_page_allowed, is_owner_role
from app.routers.shared import templates
from app.routers.tg.bot_api import _bot_api

MAX_MESSAGE_UNITS = 4096
JOB_TYPE = "telegram_notice"
PREVIEW_TTL_SECONDS = 600
SEND_INTERVAL_SECONDS = 0.1
logger = get_logger("admin-notifications")
_notification_tasks: set[asyncio.Task] = set()


class NotificationPreviewBody(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_MESSAGE_UNITS)


class NotificationSendBody(BaseModel):
    preview_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    text: str = Field(min_length=1, max_length=MAX_MESSAGE_UNITS)


def _audience_hash(text: str, tg_ids: list[int]) -> str:
    digest = hashlib.sha256(text.encode("utf-8"))
    for tg_id in tg_ids:
        digest.update(b"\0")
        digest.update(str(tg_id).encode("ascii"))
    return digest.hexdigest()


async def _audience(conn) -> list[int]:
    rows = await conn.fetch(
        "SELECT tg_id FROM tg_users WHERE blocked_at IS NULL ORDER BY tg_id"
    )
    return [int(row["tg_id"]) for row in rows]


async def _update_job(
    job_id: str, *, status: str, step: str, progress: int,
    delivered: int, unresolved: int, total: int, text_hash: str, error: str = "",
) -> None:
    async with db._pool.acquire() as conn:
        await conn.execute(
            "UPDATE admin_jobs SET status=$1, step=$2, progress=$3, error=$4, "
            "result=$5, updated_at=NOW() WHERE id=$6 AND job_type=$7",
            status,
            step[:160],
            min(max(int(progress), 0), 100),
            error[:300],
            json.dumps({
                "recipient_count": total,
                "delivered_count": delivered,
                "unresolved_count": unresolved,
                "text_hash": text_hash,
            }),
            job_id,
            JOB_TYPE,
        )


async def _run_notification_job(job_id: str, text: str, tg_ids: list[int]) -> None:
    delivered = 0
    unresolved = 0
    total = len(tg_ids)
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    try:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=10)
        ) as http:
            for index, tg_id in enumerate(tg_ids, start=1):
                try:
                    await _bot_api(
                        "sendMessage", {"chat_id": tg_id, "text": text}, session=http
                    )
                except Exception:
                    unresolved += 1
                else:
                    delivered += 1
                await _update_job(
                    job_id,
                    status="running",
                    step=f"обработано {index} из {total}",
                    progress=index * 100 // total,
                    delivered=delivered,
                    unresolved=unresolved,
                    total=total,
                    text_hash=text_hash,
                )
                # Reserve headroom under Telegram's bulk-message limit for other bot sends.
                await asyncio.sleep(SEND_INTERVAL_SECONDS)
        if unresolved:
            logger.warning(
                "[NOTIFICATIONS] Unconfirmed deliveries job=%s count=%s total=%s",
                job_id, unresolved, total,
            )
        await _update_job(
            job_id,
            status="ready" if unresolved == 0 else "partial",
            step="отправка завершена" if unresolved == 0 else "часть доставок не подтверждена",
            progress=100,
            delivered=delivered,
            unresolved=unresolved,
            total=total,
            text_hash=text_hash,
        )
    except asyncio.CancelledError:
        try:
            await _update_job(
                job_id, status="interrupted", step="проверьте частичную отправку",
                progress=100, delivered=delivered, unresolved=unresolved, total=total,
                text_hash=text_hash,
                error="задание прервано; часть сообщений могла быть доставлена",
            )
        finally:
            raise
    except Exception as exc:
        logger.error("[NOTIFICATIONS] Job interrupted job=%s error=%s", job_id, type(exc).__name__)
        try:
            await _update_job(
                job_id, status="interrupted", step="проверьте частичную отправку",
                progress=100, delivered=delivered, unresolved=unresolved, total=total,
                text_hash=text_hash,
                error="задание прервано; часть сообщений могла быть доставлена",
            )
        except Exception:
            logger.error("[NOTIFICATIONS] Could not persist interrupted job=%s", job_id)

def register(app):
    @app.get("/notifications", response_class=HTMLResponse)
    async def notifications_page(r: Request):
        session = db.get_session(r) or {}
        if not _admin_page_allowed(r) or not is_owner_role(session.get("role", "")):
            return HTMLResponse("недостаточно прав", status_code=403)
        return templates.TemplateResponse(
            r,
            "notifications.html",
            {"request": r, "csrf_token": session.get("csrf", "")},
        )

    @app.post("/api/notifications/preview")
    async def preview_notification(body: NotificationPreviewBody, r: Request):
        session, error = _admin_api_guard(r)
        if error:
            return error
        if not is_owner_role(session.get("role", "")):
            return JSONResponse({"error": "недостаточно прав"}, status_code=403)

        text = body.text.strip()
        if not text or len(text.encode("utf-16-le")) // 2 > MAX_MESSAGE_UNITS:
            return JSONResponse({"error": "текст пуст или превышает лимит Telegram"}, status_code=422)
        if not settings.bot_token:
            return JSONResponse({"error": "отправка Telegram не настроена"}, status_code=503)

        try:
            async with db._pool.acquire() as conn:
                tg_ids = await _audience(conn)
                if not tg_ids:
                    return JSONResponse({"error": "в аудитории нет пользователей"}, status_code=422)
                preview_id = secrets.token_hex(16)
                preview = json.dumps({
                    "recipient_count": len(tg_ids),
                    "audience_hash": _audience_hash(text, tg_ids),
                    "expires_at": int(time.time()) + PREVIEW_TTL_SECONDS,
                }, ensure_ascii=False)
                await conn.execute(
                    "INSERT INTO admin_jobs "
                    "(id, job_type, actor_user_id, server_id, status, step, progress, result) "
                    "VALUES ($1, $2, $3, NULL, 'previewed', 'предпросмотр готов', 0, $4)",
                    preview_id, JOB_TYPE, int(session["user_id"]), preview,
                )
        except Exception as exc:
            logger.error("[NOTIFICATIONS] Could not create audience preview: %s", type(exc).__name__)
            return JSONResponse({"error": "не удалось подготовить аудиторию"}, status_code=503)

        return JSONResponse({"preview_id": preview_id, "recipient_count": len(tg_ids)})

    @app.post("/api/notifications/send")
    async def send_notification(body: NotificationSendBody, r: Request):
        session, error = _admin_api_guard(r)
        if error:
            return error
        if not is_owner_role(session.get("role", "")):
            return JSONResponse({"error": "недостаточно прав"}, status_code=403)

        text = body.text.strip()
        if not text or len(text.encode("utf-16-le")) // 2 > MAX_MESSAGE_UNITS:
            return JSONResponse({"error": "текст пуст или превышает лимит Telegram"}, status_code=422)
        actor_id = int(session["user_id"])
        text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        try:
            async with db._pool.acquire() as conn:
                await conn.execute(
                    "UPDATE admin_jobs SET status='interrupted', "
                    "step='проверьте частичную отправку', progress=100, "
                    "error='задание прервано; часть сообщений могла быть доставлена', "
                    "updated_at=NOW() WHERE job_type=$1 "
                    "AND status IN ('queued', 'running') "
                    "AND updated_at < NOW() - INTERVAL '1 minute'",
                    JOB_TYPE,
                )
                preview = await conn.fetchrow(
                    "SELECT status, actor_user_id, result FROM admin_jobs "
                    "WHERE id=$1 AND job_type=$2",
                    body.preview_id, JOB_TYPE,
                )
                if not preview or int(preview["actor_user_id"]) != actor_id:
                    return JSONResponse({"error": "предпросмотр не найден"}, status_code=404)
                saved = json.loads(preview["result"] or "{}")
                if preview["status"] in {"queued", "running", "ready", "partial", "interrupted"}:
                    if secrets.compare_digest(str(saved.get("text_hash", "")), text_hash):
                        return JSONResponse({"job_id": body.preview_id}, status_code=202)
                    return JSONResponse({"error": "предпросмотр уже использован с другим текстом"}, status_code=409)
                if preview["status"] != "previewed":
                    return JSONResponse({"error": "предпросмотр уже использован"}, status_code=409)
                if int(saved.get("expires_at", 0)) < int(time.time()):
                    return JSONResponse({"error": "предпросмотр устарел; проверьте аудиторию заново"}, status_code=409)
                tg_ids = await _audience(conn)
                if (
                    not tg_ids
                    or int(saved.get("recipient_count", -1)) != len(tg_ids)
                    or not secrets.compare_digest(
                        str(saved.get("audience_hash", "")),
                        _audience_hash(text, tg_ids),
                    )
                ):
                    await conn.execute(
                        "UPDATE admin_jobs SET status='expired', step='аудитория изменилась', "
                        "updated_at=NOW() WHERE id=$1 AND job_type=$2 AND status='previewed'",
                        body.preview_id, JOB_TYPE,
                    )
                    return JSONResponse({"error": "текст или аудитория изменились; создайте новый предпросмотр"}, status_code=409)
                total = len(tg_ids)
                claimed = await conn.fetchrow(
                    "UPDATE admin_jobs SET status='queued', step='ожидание отправки', progress=0, "
                    "result=$1, updated_at=NOW() WHERE id=$2 AND job_type=$3 "
                    "AND status='previewed' AND actor_user_id=$4 RETURNING id",
                    json.dumps({
                        "recipient_count": total,
                        "delivered_count": 0,
                        "unresolved_count": 0,
                        "text_hash": text_hash,
                    }),
                    body.preview_id, JOB_TYPE, actor_id,
                )
                if not claimed:
                    current = await conn.fetchrow(
                        "SELECT status, result FROM admin_jobs "
                        "WHERE id=$1 AND job_type=$2 AND actor_user_id=$3",
                        body.preview_id, JOB_TYPE, actor_id,
                    )
                    if current and current["status"] in {
                        "queued", "running", "ready", "partial", "interrupted",
                    }:
                        current_result = json.loads(current["result"] or "{}")
                        if secrets.compare_digest(
                            str(current_result.get("text_hash", "")), text_hash,
                        ):
                            return JSONResponse({"job_id": body.preview_id}, status_code=202)
                    return JSONResponse({"error": "предпросмотр уже использован"}, status_code=409)
        except Exception as exc:
            if getattr(exc, "sqlstate", "") == "23505":
                return JSONResponse({"error": "другое уведомление уже отправляется"}, status_code=409)
            logger.error("[NOTIFICATIONS] Could not start send job: %s", type(exc).__name__)
            return JSONResponse({"error": "не удалось начать отправку"}, status_code=503)

        task = asyncio.create_task(
            _run_notification_job(body.preview_id, text, tg_ids),
            name=f"telegram-notice-{body.preview_id}",
        )
        _notification_tasks.add(task)
        task.add_done_callback(_notification_tasks.discard)
        return JSONResponse({"job_id": body.preview_id}, status_code=202)

    @app.get("/api/notifications/jobs/{job_id}")
    async def notification_job_status(job_id: str, r: Request):
        session, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        if not is_owner_role(session.get("role", "")):
            return JSONResponse({"error": "недостаточно прав"}, status_code=403)
        try:
            async with db._pool.acquire() as conn:
                await conn.execute(
                    "UPDATE admin_jobs SET status='interrupted', step='проверьте частичную отправку', "
                    "progress=100, error='задание прервано; часть сообщений могла быть доставлена', "
                    "updated_at=NOW() WHERE id=$1 AND job_type=$2 "
                    "AND status IN ('queued', 'running') "
                    "AND updated_at < NOW() - INTERVAL '1 minute'",
                    job_id, JOB_TYPE,
                )
                row = await conn.fetchrow(
                    "SELECT status, step, progress, error, result, actor_user_id FROM admin_jobs "
                    "WHERE id=$1 AND job_type=$2",
                    job_id, JOB_TYPE,
                )
        except Exception as exc:
            logger.error("[NOTIFICATIONS] Could not read job status: %s", type(exc).__name__)
            return JSONResponse({"error": "статус отправки недоступен"}, status_code=503)
        if not row or int(row["actor_user_id"]) != int(session["user_id"]):
            return JSONResponse({"error": "отправка не найдена"}, status_code=404)
        try:
            result = json.loads(row["result"] or "{}")
        except (TypeError, json.JSONDecodeError):
            result = {}
        return {
            "status": str(row["status"]),
            "step": str(row["step"] or ""),
            "progress": int(row["progress"] or 0),
            "error": str(row["error"] or ""),
            "recipient_count": int(result.get("recipient_count", 0)),
            "delivered_count": int(result.get("delivered_count", 0)),
            "unresolved_count": int(result.get("unresolved_count", 0)),
        }
