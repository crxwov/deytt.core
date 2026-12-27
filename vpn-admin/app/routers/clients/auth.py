from app.routers.shared import (
    Form,
    HTMLResponse,
    RedirectResponse,
    Request,
    bcrypt,
    db,
    get_client_ip,
    logger,
    login_limiter,
    settings,
    templates,
)
import hmac
import secrets

from app.admin_mfa import decrypt_mfa_secret
from app.security import is_protected_ip
from fastapi.responses import Response

# Constant-cost dummy hash matching production bcrypt rounds=12 so unknown
# usernames take the same time as existing accounts.
_DUMMY_PASSWORD_HASH: bytes = bcrypt.hashpw(
    b"deytt-admin-login-timing-guard", bcrypt.gensalt(rounds=12)
)


def _home_for_role(role: str) -> str:
    return {
        "owner": "/clients",
        "admin": "/clients",
        "support": "/users",
        "network_operator": "/servers",
        "observer": "/ops",
    }.get(role, "/security")


async def _audit_login(event_type: str, user_id: int | None, role: str, ip: str) -> None:
    try:
        await db.append_admin_audit_event(
            event_type,
            actor_user_id=user_id,
            actor_role=role,
            method="POST",
            route="/admin/login",
            status_code=401 if event_type.endswith("_failed") else 303,
            client_ip=ip,
        )
    except Exception as exc:
        logger.error("[AUDIT] Login event could not be stored: %s", type(exc).__name__)


def _set_admin_cookie(response: Response, token: str) -> None:
    response.delete_cookie(
        key="session_token", path="/", httponly=True, secure=True, samesite="lax"
    )
    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="strict",
        max_age=86400,
        path="/admin",
    )


def _set_trusted_device_cookie(response: Response, token: str) -> None:
    response.delete_cookie(
        key="admin_device_token", path="/", httponly=True, secure=True, samesite="lax"
    )
    response.set_cookie(
        key="admin_device_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="strict",
        max_age=30 * 86400,
        path="/admin",
    )


def register(app):
    @app.get("", response_class=HTMLResponse, name="admin_index_without_slash")
    @app.get("/", response_class=HTMLResponse)
    async def index(r: Request):
        session = db.get_session(r)
        if session and session.get("mfa_verified"):
            return RedirectResponse(
                url=_home_for_role(session.get("role", "")), status_code=302
            )
        if session:
            return RedirectResponse(url="/security/mfa", status_code=303)
        device_cookie = r.cookies.get("admin_device_token", "")
        return templates.TemplateResponse(
            r, "login.html", {
                "request": r,
                "has_device_cookie": bool(device_cookie),
                "mfa_required": False,
                "error": "",
            }
        )

    @app.post("/login")
    async def login(
        r: Request,
        username: str = Form(...),
        password: str = Form(...),
        mfa_code: str = Form(default=""),
    ):
        client_ip = get_client_ip(r)
        device_cookie = r.cookies.get("admin_device_token", "")
        if await login_limiter.is_blocked(client_ip):
            if await login_limiter.is_permanent_ban(client_ip):
                return templates.TemplateResponse(
                    r,
                    "login.html",
                    {
                        "request": r,
                        "has_device_cookie": bool(device_cookie),
                        "error": "доступ заблокирован навсегда из-за подозрительной активности",
                    },
                    status_code=403,
                )
            remaining = await login_limiter.get_remaining_seconds(client_ip)
            return templates.TemplateResponse(
                r,
                "login.html",
                {
                    "request": r,
                    "has_device_cookie": bool(device_cookie),
                    "error": f"слишком много попыток. повторите через {remaining // 60} мин {remaining % 60} сек",
                },
                status_code=429,
            )

        async with db.connect() as d:
            row = await (
                await d.execute(
                    "SELECT id, password, is_admin, admin_role, mfa_secret_enc, "
                    "mfa_enabled, recovery_codes, is_active FROM users WHERE username=?",
                    (username,),
                )
            ).fetchone()

        stored_hash = (
            row[1].encode("utf-8")
            if row and isinstance(row[1], str) and row[1].startswith("$2")
            else _DUMMY_PASSWORD_HASH
        )
        try:
            checked = bcrypt.checkpw(password.encode("utf-8"), stored_hash)
        except (ValueError, TypeError):
            checked = False
        password_valid = bool(row and row[7] and checked)
        if not password_valid:
            blocked = await login_limiter.record_failed_attempt(client_ip, reason="login_failed")
            await _audit_login("login_failed", None, "", client_ip)
            status_code = 401
            if blocked:
                if not is_protected_ip(client_ip):
                    error_msg = "слишком много попыток. IP заблокирован навсегда"
                    status_code = 403
                else:
                    error_msg = "слишком много попыток. вход заблокирован на 15 минут"
            else:
                attempts_left = await login_limiter.get_attempts_left(client_ip)
                error_msg = f"неверный логин или пароль. осталось попыток: {attempts_left}"
            return templates.TemplateResponse(
                r,
                "login.html",
                {"request": r, "has_device_cookie": bool(device_cookie), "error": error_msg},
                status_code=status_code,
            )

        role = row[3] or ("owner" if row[2] else "")
        if role not in {"owner", "support", "network_operator", "observer"}:
            logger.warning("[AUTH] Admin login denied for a non-admin account")
            blocked = await login_limiter.record_failed_attempt(client_ip, reason="login_failed")
            await _audit_login("login_failed", None, "", client_ip)
            status_code = 401
            if blocked:
                if not is_protected_ip(client_ip):
                    error_msg = "слишком много попыток. IP заблокирован навсегда"
                    status_code = 403
                else:
                    error_msg = "слишком много попыток. вход заблокирован на 15 минут"
            else:
                attempts_left = await login_limiter.get_attempts_left(client_ip)
                error_msg = f"неверный логин или пароль. осталось попыток: {attempts_left}"
            return templates.TemplateResponse(
                r,
                "login.html",
                {"request": r, "has_device_cookie": bool(device_cookie), "error": error_msg},
                status_code=status_code,
            )

        if row[5]:
            is_trusted = False
            if device_cookie:
                try:
                    is_trusted = await db.is_trusted_device(row[0], device_cookie)
                except Exception as exc:
                    logger.warning("[AUTH] is_trusted_device check error: %s", exc)

            # Known device cookie recognized -> Skip MFA!
            if is_trusted:
                await login_limiter.reset(client_ip)
                token = await db.create_session(row[0], role=role, mfa_verified=True)
                await _audit_login("login_succeeded", row[0], role, client_ip)
                response = RedirectResponse(url=_home_for_role(role), status_code=303)
                _set_admin_cookie(response, token)
                _set_trusted_device_cookie(response, device_cookie)
                return response

            # Cookie is new/unknown/missing -> require MFA code
            clean_code = (mfa_code or "").strip()
            if not clean_code:
                # Prompt user for MFA code with clear notice about unrecognized device
                return templates.TemplateResponse(
                    r,
                    "login.html",
                    {
                        "request": r,
                        "username": username,
                        "mfa_required": True,
                        "has_device_cookie": False,
                        "info": "новое устройство или новые куки: введите код mfa для подтверждения",
                    },
                    status_code=200,
                )

            try:
                secret = decrypt_mfa_secret(
                    row[4] or "", settings.admin_mfa_encryption_key
                )
            except ValueError as exc:
                logger.error("[AUTH] MFA configuration invalid: %s", exc)
                return templates.TemplateResponse(
                    r,
                    "login.html",
                    {"request": r, "error": "не настроен ключ MFA на сервере"},
                    status_code=503,
                )
            verified = await db.consume_admin_totp_code(row[0], secret, clean_code)
            if not verified:
                verified = await db.consume_admin_recovery_code(row[0], clean_code)
            if not verified:
                blocked = await login_limiter.record_failed_attempt(client_ip, reason="mfa_failed")
                await _audit_login("mfa_failed", row[0], role, client_ip)
                status_code = 401
                if blocked:
                    if not is_protected_ip(client_ip):
                        error_msg = "слишком много попыток. IP заблокирован навсегда"
                        status_code = 403
                    else:
                        error_msg = "слишком много попыток. вход заблокирован на 15 минут"
                else:
                    error_msg = "неверный код подтверждения"
                return templates.TemplateResponse(
                    r,
                    "login.html",
                    {
                        "request": r,
                        "username": username,
                        "mfa_required": True,
                        "has_device_cookie": False,
                        "error": error_msg,
                    },
                    status_code=status_code,
                )

            # MFA verified on new device -> remember device with secure cookie!
            new_device_token = secrets.token_urlsafe(32)
            try:
                await db.register_trusted_device(
                    row[0],
                    new_device_token,
                    user_agent=r.headers.get("user-agent", ""),
                    ip=client_ip,
                )
            except Exception as exc:
                logger.warning("[AUTH] register_trusted_device error: %s", exc)

            await login_limiter.reset(client_ip)
            token = await db.create_session(
                row[0], role=role, mfa_verified=True, mfa_fresh=True
            )
            await _audit_login("login_succeeded", row[0], role, client_ip)
            response = RedirectResponse(url=_home_for_role(role), status_code=303)
            _set_admin_cookie(response, token)
            _set_trusted_device_cookie(response, new_device_token)
            return response

        try:
            await db.ensure_pending_mfa_secret(row[0])
        except ValueError as exc:
            logger.error("[AUTH] MFA setup unavailable: %s", exc)
            return templates.TemplateResponse(
                r,
                "login.html",
                {"request": r, "error": "не настроен ключ MFA на сервере"},
                status_code=503,
            )
        await login_limiter.reset(client_ip)
        token = await db.create_session(
            row[0], role=role, mfa_verified=False, mfa_enrollment_pending=True
        )
        await _audit_login("mfa_enrollment_started", row[0], role, client_ip)
        response = RedirectResponse(url="/security/mfa", status_code=303)
        _set_admin_cookie(response, token)
        return response

    @app.post("/logout")
    async def logout(r: Request, csrf_token: str = Form(default="")):
        if (r.headers.get("sec-fetch-site") or "").lower() == "cross-site":
            return RedirectResponse(url="/", status_code=403)
        session = db.get_session(r)
        provided = csrf_token or r.headers.get("x-csrf-token", "")
        if not session or not hmac.compare_digest(
            str(provided), str(session.get("csrf") or "")
        ):
            return RedirectResponse(url="/", status_code=403)
        try:
            await db.append_admin_audit_event(
                "logout",
                actor_user_id=session.get("user_id"),
                actor_role=session.get("role", ""),
                method="POST",
                route="/admin/logout",
                status_code=303,
                client_ip=get_client_ip(r),
            )
        except Exception as exc:
            logger.error("[AUDIT] Logout event could not be stored: %s", type(exc).__name__)
        token = r.cookies.get("session_token")
        if token:
            await db.delete_session(token)
        response = RedirectResponse(url="/", status_code=303)
        response.delete_cookie("session_token", path="/", samesite="lax")
        response.delete_cookie("session_token", path="/admin", samesite="strict")
        return response
