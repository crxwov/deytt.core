"""MFA enrollment, staff access, session revocation, and security history."""

from __future__ import annotations

import hmac
import json
import re
import secrets
import time
from urllib.parse import quote, urlsplit

import bcrypt
from fastapi import Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app.admin_mfa import decrypt_mfa_secret, generate_recovery_codes
from app.config import settings
from app.database import db
from app.logging_config import get_logger
from app.routers._shared.admin import _admin_api_guard, _admin_page_allowed
from app.routers.shared import templates

logger = get_logger("admin-security")
from app.security import get_client_ip, login_limiter


ROLES = {"owner", "support", "network_operator", "observer"}
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,64}$")


def _safe_step_up_next(value: str) -> str:
    target = urlsplit(str(value or ""))
    if (
        target.scheme
        or target.netloc
        or not target.path.startswith("/admin/")
        or target.path == "/admin/security/step-up"
        or "\r" in target.path
        or "\n" in target.path
    ):
        return "/admin/dashboard"
    return target.path + (f"?{target.query}" if target.query else "")


def _set_cookie(response, token: str) -> None:
    response.delete_cookie(
        "session_token", path="/", httponly=True, secure=True, samesite="lax",
    )
    response.set_cookie(
        "session_token", token, httponly=True, secure=True,
        samesite="strict", max_age=86400, path="/admin",
    )


def _set_trusted_device_cookie(response, token: str) -> None:
    response.delete_cookie(
        "admin_device_token", path="/", httponly=True, secure=True, samesite="lax",
    )
    response.set_cookie(
        "admin_device_token", token, httponly=True, secure=True,
        samesite="strict", max_age=30 * 86400, path="/admin",
    )


async def _revoke_user_sessions(user_id: int, *, except_session_id: str = "") -> None:
    async with db._pool.acquire() as conn:
        rows = await conn.fetch("SELECT token, data FROM sessions")
        for row in rows:
            try:
                data = json.loads(row["data"])
            except (TypeError, json.JSONDecodeError):
                continue
            if int(data.get("user_id", 0)) != user_id:
                continue
            if except_session_id and data.get("session_id") == except_session_id:
                continue
            await conn.execute("DELETE FROM sessions WHERE token=$1", row["token"])
            db._sessions.pop(row["token"], None)


async def _session_rows(actor: dict) -> list[dict]:
    is_owner = actor.get("role") in {"owner", "admin"}
    now = time.time()
    output = []
    async with db._pool.acquire() as conn:
        rows = await conn.fetch("SELECT token, data FROM sessions")
        staff = {}
        if is_owner:
            staff = {
                int(row["id"]): (row["username"], row["admin_role"])
                for row in await conn.fetch(
                    "SELECT id, username, admin_role FROM users WHERE is_admin=1"
                )
            }
        for row in rows:
            try:
                data = json.loads(row["data"])
                user_id = int(data["user_id"])
                created = float(data.get("created_at", 0))
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                continue
            if data.get("expires_at", 0) < now or not data.get("session_id"):
                continue
            if not is_owner and user_id != int(actor["user_id"]):
                continue
            account = staff.get(user_id, ("", ""))
            output.append({
                "id": data["session_id"],
                "user_id": user_id,
                "username": account[0],
                "role": account[1] or data.get("role", ""),
                "created_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(created)),
                "current": data["session_id"] == actor.get("session_id"),
            })
    return sorted(output, key=lambda item: item["created_at"], reverse=True)


def register(app) -> None:
    @app.get("/security/mfa", response_class=HTMLResponse)
    async def mfa_setup_page(request: Request):
        session = db.get_session(request)
        if not session or not session.get("mfa_enrollment_pending"):
            return RedirectResponse("/", status_code=303)
        if session.get("mfa_verified"):
            return RedirectResponse("/security", status_code=303)
        async with db.connect() as connection:
            row = await (
                await connection.execute(
                    "SELECT mfa_secret_enc, mfa_enabled FROM users WHERE id=?",
                    (session["user_id"],),
                )
            ).fetchone()
        if not row or row[1]:
            return RedirectResponse("/", status_code=303)
        try:
            secret = decrypt_mfa_secret(row[0] or "", settings.admin_mfa_encryption_key)
        except ValueError:
            return HTMLResponse("ключ MFA не настроен на сервере", status_code=503)
        label = quote(f"deytt./vpn:{session.get('username') or session['user_id']}", safe="")
        issuer = quote("deytt./vpn", safe="")
        otp_uri = (
            f"otpauth://totp/{label}?secret={secret}&issuer={issuer}"
            "&algorithm=SHA1&digits=6&period=30"
        )
        return templates.TemplateResponse(
            request, "security_mfa.html", {
                "request": request, "csrf_token": session.get("csrf", ""),
                "secret": secret, "otp_uri": otp_uri, "error": "",
            },
        )

    @app.post("/security/mfa", response_class=HTMLResponse)
    async def mfa_setup_confirm(
        request: Request,
        code: str = Form(...),
        csrf_token: str = Form(...),
    ):
        session = db.get_session(request)
        if (
            not session
            or session.get("mfa_verified")
            or not session.get("mfa_enrollment_pending")
        ):
            return RedirectResponse("/", status_code=303)
        if not hmac.compare_digest(str(csrf_token), str(session.get("csrf") or "")):
            return HTMLResponse("сессия устарела, обновите страницу", status_code=403)
        client_ip = get_client_ip(request)
        if await login_limiter.is_blocked(client_ip):
            return HTMLResponse("слишком много попыток; попробуйте позже", status_code=429)
        async with db.connect() as connection:
            row = await (
                await connection.execute(
                    "SELECT mfa_secret_enc, mfa_enabled FROM users WHERE id=?",
                    (session["user_id"],),
                )
            ).fetchone()
        if not row or row[1]:
            return RedirectResponse("/", status_code=303)
        try:
            secret = decrypt_mfa_secret(row[0] or "", settings.admin_mfa_encryption_key)
        except ValueError:
            return HTMLResponse("ключ MFA не настроен на сервере", status_code=503)
        codes, hashes = generate_recovery_codes()
        if not await db.enable_admin_mfa(
            session["user_id"], hashes, secret, code
        ):
            await login_limiter.record_failed_attempt(client_ip)
            return templates.TemplateResponse(
                request, "security_mfa.html", {
                    "request": request, "csrf_token": session.get("csrf", ""),
                    "secret": secret, "otp_uri": "",
                    "error": "код не совпал или уже использован; проверьте время на устройстве и повторите",
                }, status_code=400,
            )

        old_token = request.cookies.get("session_token", "")
        if old_token:
            await db.delete_session(old_token)
        token = await db.create_session(
            session["user_id"], role=session["role"], mfa_verified=True
        )
        await login_limiter.reset(client_ip)
        await db.append_admin_audit_event(
            "mfa_enrollment_completed", actor_user_id=session["user_id"],
            actor_role=session["role"], method="POST", route="/admin/security/mfa",
            status_code=200, client_ip=client_ip,
        )
        response = templates.TemplateResponse(
            request, "security_mfa_recovery.html",
            {"request": request, "recovery_codes": codes},
        )
        new_device_token = secrets.token_urlsafe(32)
        try:
            await db.register_trusted_device(
                session["user_id"], new_device_token,
                user_agent=request.headers.get("user-agent", ""),
                ip=client_ip,
            )
            _set_trusted_device_cookie(response, new_device_token)
        except Exception as exc:
            logger.warning("[ADMIN MFA] Trusted device cookie rotation failed: %s", type(exc).__name__)
        _set_cookie(response, token)
        return response

    @app.get("/security/step-up", response_class=HTMLResponse)
    async def step_up_page(request: Request, next: str = "/admin/dashboard"):
        session = db.get_session(request)
        if (
            not session
            or not session.get("mfa_verified")
            or session.get("role") not in {"owner", "admin", "network_operator"}
        ):
            return HTMLResponse("недостаточно прав", status_code=403)
        return templates.TemplateResponse(
            request, "security_step_up.html", {
                "request": request,
                "csrf_token": session.get("csrf", ""),
                "next_url": _safe_step_up_next(next),
                "error": "",
            },
        )

    @app.post("/security/step-up", response_class=HTMLResponse)
    async def step_up_confirm(
        request: Request,
        password: str = Form(...),
        code: str = Form(...),
        csrf_token: str = Form(...),
        next: str = Form("/admin/dashboard"),
    ):
        session = db.get_session(request)
        target = _safe_step_up_next(next)
        if (
            not session
            or not session.get("mfa_verified")
            or session.get("role") not in {"owner", "admin", "network_operator"}
        ):
            return HTMLResponse("недостаточно прав", status_code=403)
        if not hmac.compare_digest(str(csrf_token), str(session.get("csrf") or "")):
            return HTMLResponse("сессия устарела, обновите страницу", status_code=403)

        client_ip = get_client_ip(request)
        if await login_limiter.is_blocked(client_ip):
            return HTMLResponse("слишком много попыток; попробуйте позже", status_code=429)
        async with db.connect() as connection:
            user = await (
                await connection.execute(
                    "SELECT password, mfa_secret_enc FROM users "
                    "WHERE id=? AND is_admin=1 AND is_active=TRUE AND mfa_enabled=TRUE",
                    (session["user_id"],),
                )
            ).fetchone()
        valid_password = False
        if user and user[0]:
            try:
                valid_password = bcrypt.checkpw(password.encode("utf-8"), user[0].encode("utf-8"))
            except (ValueError, TypeError):
                valid_password = False
        valid_code = False
        if valid_password and user:
            try:
                secret = decrypt_mfa_secret(
                    user[1] or "", settings.admin_mfa_encryption_key
                )
            except ValueError:
                return HTMLResponse("не настроен ключ MFA на сервере", status_code=503)
            valid_code = await db.consume_admin_totp_code(
                int(session["user_id"]), secret, code
            )
            if not valid_code:
                valid_code = await db.consume_admin_recovery_code(
                    int(session["user_id"]), code
                )

        if not valid_password or not valid_code:
            await login_limiter.record_failed_attempt(client_ip)
            return templates.TemplateResponse(
                request, "security_step_up.html", {
                    "request": request,
                    "csrf_token": session.get("csrf", ""),
                    "next_url": target,
                    "error": "пароль или код подтверждения не совпал",
                }, status_code=400,
            )

        token = request.cookies.get("session_token", "")
        if not await db.set_session_step_up(token, str(session.get("session_id", ""))):
            return HTMLResponse("сессия завершена; войдите снова", status_code=409)
        await login_limiter.reset(client_ip)
        return RedirectResponse(target, status_code=303)

    @app.get("/security", response_class=HTMLResponse)
    async def security_page(request: Request):
        session = db.get_session(request)
        if not session or not _admin_page_allowed(request):
            return RedirectResponse("/", status_code=303)
        sessions = await _session_rows(session)
        is_owner = session.get("role") in {"owner", "admin"}
        staff, events = [], []
        if is_owner:
            async with db._pool.acquire() as conn:
                staff = await conn.fetch(
                    "SELECT id, username, admin_role, is_active, mfa_enabled "
                    "FROM users WHERE is_admin=1 ORDER BY username"
                )
                events = await conn.fetch(
                    "SELECT event_type, actor_user_id, actor_role, method, route, "
                    "status_code, client_ip, created_at FROM admin_audit_events "
                    "ORDER BY created_at DESC LIMIT 100"
                )
        trusted_devices = []
        try:
            trusted_devices = await db.get_user_trusted_devices(session["user_id"])
        except Exception:
            trusted_devices = []
        return templates.TemplateResponse(
            request, "security.html", {
                "request": request, "csrf_token": session.get("csrf", ""),
                "session": session, "sessions": sessions, "staff": staff,
                "events": events, "is_owner": is_owner,
                "trusted_devices": trusted_devices,
            },
        )

    @app.post("/security/devices/{device_id}/revoke")
    async def revoke_device(
        request: Request,
        device_id: int,
        csrf_token: str = Form(...),
    ):
        session = db.get_session(request)
        if not session or not session.get("mfa_verified"):
            return HTMLResponse("недостаточно прав", status_code=403)
        if not hmac.compare_digest(str(csrf_token), str(session.get("csrf") or "")):
            return HTMLResponse("сессия устарела, обновите страницу", status_code=403)
        await db.revoke_trusted_device(session["user_id"], device_id)
        client_ip = get_client_ip(request)
        await db.append_admin_audit_event(
            "trusted_device_revoked",
            actor_user_id=session["user_id"],
            actor_role=session.get("role", ""),
            method="POST",
            route=f"/admin/security/devices/{device_id}/revoke",
            status_code=303,
            client_ip=client_ip,
        )
        return RedirectResponse("/security", status_code=303)

    @app.post("/api/security/sessions/{session_id}/revoke")
    async def revoke_session(session_id: str, request: Request):
        session, error = _admin_api_guard(request)
        if error:
            return error
        target_user_id = None
        target_token = None
        async with db._pool.acquire() as conn:
            rows = await conn.fetch("SELECT token, data FROM sessions")
            for row in rows:
                try:
                    data = json.loads(row["data"])
                except (TypeError, json.JSONDecodeError):
                    continue
                if data.get("session_id") == session_id:
                    target_user_id = int(data.get("user_id", 0))
                    target_token = row["token"]
                    break
            allowed = target_user_id == int(session["user_id"]) or session.get("role") in {"owner", "admin"}
            if target_token and allowed:
                await conn.execute("DELETE FROM sessions WHERE token=$1", target_token)
                db._sessions.pop(target_token, None)
        if not target_token:
            return JSONResponse({"error": "сессия не найдена"}, status_code=404)
        if not allowed:
            return JSONResponse({"error": "недостаточно прав"}, status_code=403)
        response = JSONResponse({"ok": True})
        if session_id == session.get("session_id"):
            response.delete_cookie("session_token", path="/admin", samesite="strict")
        return response

    @app.post("/api/security/sessions/revoke-others")
    async def revoke_other_sessions(request: Request):
        session, error = _admin_api_guard(request)
        if error:
            return error
        before = len(await _session_rows(session))
        await _revoke_user_sessions(
            int(session["user_id"]), except_session_id=str(session.get("session_id", ""))
        )
        after = len(await _session_rows(session))
        return JSONResponse({"revoked": max(0, before - after)})

    @app.get("/api/security/staff")
    async def list_staff(request: Request):
        session, error = _admin_api_guard(request, require_csrf=False)
        if error:
            return error
        if session.get("role") not in {"owner", "admin"}:
            return JSONResponse({"error": "недостаточно прав"}, status_code=403)
        async with db._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id, username, admin_role, is_active, mfa_enabled "
                "FROM users WHERE is_admin=1 ORDER BY username"
            )
        return JSONResponse([dict(row) for row in rows])

    @app.post("/api/security/staff")
    async def create_staff(request: Request):
        _, error = _admin_api_guard(request)
        if error:
            return error
        body = await request.json()
        username = str(body.get("username", "")).strip()
        role = str(body.get("role", ""))
        if not USERNAME_RE.fullmatch(username) or role not in ROLES:
            return JSONResponse({"error": "укажите логин и допустимую роль"}, status_code=400)
        password = secrets.token_urlsafe(18)
        hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        try:
            async with db.connect() as connection:
                row = await (
                    await connection.execute(
                        "INSERT INTO users (username, password, is_admin, admin_role, "
                        "is_active, mfa_enabled, recovery_codes) "
                        "VALUES (?, ?, 1, ?, TRUE, FALSE, '[]') RETURNING id",
                        (username, hashed, role),
                    )
                ).fetchone()
                await connection.commit()
        except Exception as exc:
            if getattr(exc, "sqlstate", "") == "23505":
                return JSONResponse({"error": "такой логин уже существует"}, status_code=409)
            raise
        return JSONResponse(
            {"id": int(row[0]), "username": username, "role": role, "temporary_password": password},
            status_code=201,
        )

    @app.patch("/api/security/staff/{user_id}")
    async def update_staff(user_id: int, request: Request):
        session, error = _admin_api_guard(request)
        if error:
            return error
        if session.get("role") not in {"owner", "admin"}:
            return JSONResponse({"error": "недостаточно прав"}, status_code=403)
        body = await request.json()
        role = str(body.get("role", ""))
        active = body.get("active")
        if role not in ROLES or not isinstance(active, bool):
            return JSONResponse({"error": "укажите роль и состояние учётной записи"}, status_code=400)
        if user_id == int(session["user_id"]) and (role != "owner" or not active):
            return JSONResponse({"error": "нельзя отключить или понизить свою учётную запись"}, status_code=409)
        revoked_tokens = []
        async with db._pool.acquire() as conn:
            async with conn.transaction():
                # Serialize owner changes so two concurrent requests cannot remove the last owner.
                await conn.fetch(
                    "SELECT id FROM users WHERE is_admin=1 AND admin_role='owner' "
                    "AND is_active=TRUE ORDER BY id FOR UPDATE"
                )
                current = await conn.fetchrow(
                    "SELECT admin_role, is_active FROM users WHERE id=$1 AND is_admin=1 FOR UPDATE",
                    user_id,
                )
                if not current:
                    return JSONResponse({"error": "учётная запись не найдена"}, status_code=404)
                if current["admin_role"] == "owner" and (
                    role != "owner" or not active or not current["is_active"]
                ):
                    owners = await conn.fetchval(
                        "SELECT COUNT(*) FROM users WHERE is_admin=1 AND admin_role='owner' "
                        "AND is_active=TRUE AND id<>$1",
                        user_id,
                    )
                    if not owners:
                        return JSONResponse({"error": "нужен хотя бы один владелец"}, status_code=409)
                changed = (
                    current["admin_role"] != role
                    or bool(current["is_active"]) != active
                )
                if changed:
                    for row in await conn.fetch("SELECT token, data FROM sessions"):
                        try:
                            data = json.loads(row["data"])
                            belongs_to_user = int(data.get("user_id", 0)) == user_id
                        except (TypeError, ValueError, json.JSONDecodeError):
                            continue
                        if belongs_to_user:
                            await conn.execute(
                                "DELETE FROM sessions WHERE token=$1", row["token"]
                            )
                            revoked_tokens.append(row["token"])
                await conn.execute(
                    "UPDATE users SET admin_role=$1, is_active=$2 WHERE id=$3",
                    role, active, user_id,
                )
                if changed:
                    await conn.execute(
                        "UPDATE admin_trusted_devices SET is_active=FALSE WHERE user_id=$1",
                        user_id,
                    )
        for token in revoked_tokens:
            db._sessions.pop(token, None)
        return JSONResponse({"ok": True})

    @app.post("/api/security/staff/{user_id}/reset-mfa")
    async def reset_staff_mfa(user_id: int, request: Request):
        session, error = _admin_api_guard(request)
        if error:
            return error
        if session.get("role") not in {"owner", "admin"} or user_id == int(session["user_id"]):
            return JSONResponse({"error": "недостаточно прав для сброса MFA"}, status_code=403)
        async with db._pool.acquire() as conn:
            result = await conn.execute(
                "UPDATE users SET mfa_secret_enc=NULL, mfa_enabled=FALSE, "
                "recovery_codes='[]' WHERE id=$1 AND is_admin=1",
                user_id,
            )
            if result.endswith(" 0"):
                return JSONResponse({"error": "учётная запись не найдена"}, status_code=404)
            await conn.execute(
                "UPDATE admin_trusted_devices SET is_active=FALSE WHERE user_id=$1",
                user_id,
            )
        await _revoke_user_sessions(user_id)
        return JSONResponse({"ok": True})

    @app.get("/api/security/banned-ips")
    async def list_banned_ips(request: Request):
        session, error = _admin_api_guard(request)
        if error:
            return error
        if session.get("role") not in {"owner", "admin"}:
            return JSONResponse({"error": "недостаточно прав"}, status_code=403)
        from app.security import login_limiter

        return JSONResponse({"bans": await login_limiter.list_bans()})

    @app.post("/api/security/unban")
    async def unban_ip(request: Request):
        session, error = _admin_api_guard(request)
        if error:
            return error
        if session.get("role") not in {"owner", "admin"}:
            return JSONResponse({"error": "недостаточно прав"}, status_code=403)
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse({"error": "некорректный json"}, status_code=400)
        raw_ip = str(payload.get("ip") or "").strip()
        from ipaddress import ip_address
        from app.security import get_client_ip, login_limiter

        try:
            normalized_ip = str(ip_address(raw_ip))
        except ValueError:
            return JSONResponse({"error": "некорректный ip"}, status_code=400)
        await login_limiter.unban(normalized_ip)
        try:
            await db.append_admin_audit_event(
                "ip_unbanned",
                actor_user_id=session.get("user_id"),
                actor_role=session.get("role", ""),
                method="POST",
                route="/admin/api/security/unban",
                status_code=200,
                client_ip=get_client_ip(request),
            )
        except Exception as exc:
            logger.warning("[ADMIN AUDIT] Unban audit event failed: %s", type(exc).__name__)
        return JSONResponse({"ok": True, "ip": normalized_ip})
