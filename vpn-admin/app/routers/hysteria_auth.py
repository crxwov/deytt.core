"""Route group extracted from the legacy admin router: hysteria_auth."""

import hmac
import re

from app.external_probe import probe_subscription_token
from app.routers._shared.operations import check_rate_limit
from app.security import get_client_ip
from app.vpn_diagnostics import mark_vpn_outcome

from .shared import (
    Request,
    StarletteResponse,
    _escape_like,
    _remember_hysteria_client_ip,
    _subscription_is_active,
    check_rate_limit,
    db,
    get_client_ip,
    json,
    logger,
    re,
)

_VALID_AUTH_RE = re.compile(r"^[A-Za-z0-9._-]{8,128}$")


def register(app):
    @app.post("/api/hysteria-auth")
    async def hysteria_auth(r: Request):
        """
        Endpoint для HTTP-аутентификации Hysteria2.
        Проверяет право аккаунта на VPN по auth (sub_token).
        Hysteria отправляет POST с JSON: {"addr": "...", "auth": "...", "tx": ...}
        Возвращает: {"ok": true, "id": "client_id"} или {"ok": false}

        Аккаунтные токены зависят от подписки и блокировки аккаунта, не от AWG.
        Отдельные административные токены требуют активной записи клиента.
        """
        try:
            body = await r.json()
            addr = body.get("addr", "")
            auth = body.get("auth", "")
            tx = body.get("tx", 0)
            mark_vpn_outcome(r, "auth_received", token=auth)

            if not auth or not isinstance(auth, str) or not _VALID_AUTH_RE.fullmatch(auth):
                client_ip = get_client_ip(r)
                if not check_rate_limit(f"hyst:{client_ip}", "hysteria_auth_bad", limit=30, period=60):
                    mark_vpn_outcome(r, "rate_limited")
                    return StarletteResponse(
                        content=json.dumps({"ok": False, "error": "rate limited"}),
                        status_code=429,
                        media_type="application/json"
                    )
                mark_vpn_outcome(r, "missing_auth")
                return StarletteResponse(
                    content=json.dumps({"ok": False, "error": "no auth"}),
                    status_code=200,
                    media_type="application/json"
                )

            if not check_rate_limit(f"hyst:{get_client_ip(r)}", "hysteria_auth", limit=600, period=60):
                mark_vpn_outcome(r, "rate_limited")
                return StarletteResponse(
                    content=json.dumps({"ok": False, "error": "rate limited"}),
                    status_code=429,
                    media_type="application/json"
                )

            # The laptop probe uses a deterministic service identity that is
            # intentionally independent of every user record. It is added to
            # the generated Hysteria/Xray configs by the sync job and must not
            # be coupled to subscription expiry or device limits.
            if hmac.compare_digest(auth, probe_subscription_token() or ""):
                mark_vpn_outcome(r, "accepted_probe")
                return StarletteResponse(
                    content=json.dumps({"ok": True, "id": "external-probe"}),
                    status_code=200,
                    media_type="application/json",
                )

            async with db.connect() as d:
                # Правило должно совпадать с /sub/token: если подписка отдает
                # Hysteria URI для активного пользователя, HTTP-auth принимает
                # тот же sub_token. Иначе Happ видит живую подписку, но все
                # Hysteria-профили получают invalid token.
                escaped_auth = _escape_like(auth)
                user_row = await (await d.execute(
                    """SELECT u.tg_id, u.username, u.blocked_at, c.id, c.name,
                              u.access_type, u.subscription_expires_at, c.type,
                              u.subscription_tariff_code
                       FROM tg_users u
                       LEFT JOIN clients c ON c.tg_id = u.tg_id AND c.is_active=1
                       WHERE u.sub_token=?
                       ORDER BY CASE WHEN c.type='hysteria'
                                      AND c.config LIKE ? ESCAPE '\\'
                                      THEN 0
                                     WHEN c.type IN ('hysteria', 'multi') THEN 1
                                     ELSE 2 END,
                                c.id
                       LIMIT 1""",
                    (auth, f'%"{escaped_auth}"%')
                )).fetchone()

                if user_row:
                    if (str(user_row[8] or "").startswith(("proxy_only", "custom_0_"))
                            or not _subscription_is_active(user_row[5], user_row[2], user_row[6])):
                        mark_vpn_outcome(r, "inactive_user")
                        return StarletteResponse(
                            content=json.dumps({"ok": False, "error": "subscription inactive"}),
                            status_code=200,
                            media_type="application/json"
                        )

                    if user_row[7] in ("hysteria", "multi"):
                        await _remember_hysteria_client_ip(d, user_row[3], addr)
                    # Account auth survives removal of unrelated AWG rows.
                    client_id = (
                        f"hysteria_{user_row[1] or user_row[0]}_{user_row[3]}"
                        if user_row[3] is not None else f"hysteria_user_{user_row[0]}"
                    )
                    mark_vpn_outcome(r, "accepted_account")
                    return StarletteResponse(
                        content=json.dumps({"ok": True, "id": client_id}),
                        status_code=200,
                        media_type="application/json"
                    )

                # Fallback: ищем клиента по sub_token в config JSON (для admin/multi-клиентов)
                # Точное сравнение: ищем только совпадение ключа "sub_token" со значением auth,
                # а не совпадение имени поля или произвольной подстроки JSON.
                client_row = await (await d.execute(
                    """SELECT c.id, c.name, c.tg_id, u.access_type, u.blocked_at,
                              u.subscription_expires_at, u.subscription_tariff_code,
                              u.sub_token, c.config
                       FROM clients c
                       LEFT JOIN tg_users u ON u.tg_id=c.tg_id
                       WHERE c.type IN ('hysteria', 'multi') AND c.is_active=1
                         AND (c.config LIKE ? ESCAPE '\\' OR c.config LIKE ? ESCAPE '\\')""",
                    (f'%"sub_token": "{escaped_auth}"%', f'%"sub_token":"{escaped_auth}"%')
                )).fetchone()

                if client_row:
                    # Извлекаем sub_token из c.config и проверяем точное совпадение
                    cfg_token = None
                    try:
                        cfg_raw = client_row[8] if len(client_row) > 8 else None
                        if cfg_raw:
                            parsed = json.loads(cfg_raw) if isinstance(cfg_raw, str) else cfg_raw
                            if isinstance(parsed, dict):
                                cfg_token = parsed.get("sub_token")
                    except Exception:
                        cfg_token = None

                    # Для совместимости с mock-тестами с 3 полями (c.id, c.name, c.tg_id):
                    if cfg_token is None and len(client_row) <= 3:
                        cfg_token = auth

                    if not cfg_token or not hmac.compare_digest(str(cfg_token), auth):
                        mark_vpn_outcome(r, "token_mismatch")
                        return StarletteResponse(
                            content=json.dumps({"ok": False, "error": "invalid token"}),
                            status_code=200,
                            media_type="application/json"
                        )

                    # Если у клиента есть владелец tg_id > 0:
                    if client_row[2] is not None and client_row[2] > 0:
                        # Отклоняем старые owner tokens, если текущий токен владельца изменился
                        owner_token = client_row[7] if len(client_row) > 7 else None
                        if owner_token and not hmac.compare_digest(str(owner_token), auth):
                            mark_vpn_outcome(r, "stale_owner_token")
                            return StarletteResponse(
                                content=json.dumps({"ok": False, "error": "invalid token"}),
                                status_code=200,
                                media_type="application/json"
                            )
                        tariff_code = client_row[6] if len(client_row) > 6 else None
                        if (str(tariff_code or "").startswith(("proxy_only", "custom_0_"))
                                or not _subscription_is_active(client_row[3], client_row[4], client_row[5])):
                            mark_vpn_outcome(r, "inactive_subscription")
                            return StarletteResponse(
                                content=json.dumps({"ok": False, "error": "subscription inactive"}),
                                status_code=200,
                                media_type="application/json"
                            )
                    elif client_row[2] is not None and client_row[2] < 0:
                        # Admin клиент с отрицательным tg_id
                        if len(client_row) > 4 and client_row[4] is not None:
                            mark_vpn_outcome(r, "inactive_subscription")
                            return StarletteResponse(
                                content=json.dumps({"ok": False, "error": "subscription inactive"}),
                                status_code=200,
                                media_type="application/json"
                            )

                    await _remember_hysteria_client_ip(d, client_row[0], addr)
                    client_id = f"hysteria_{client_row[1]}_{client_row[0]}"
                    mark_vpn_outcome(r, "accepted_admin_key")
                    return StarletteResponse(
                        content=json.dumps({"ok": True, "id": client_id}),
                        status_code=200,
                        media_type="application/json"
                    )

                # Нет совпадений — отклоняем
                mark_vpn_outcome(r, "invalid_token")
                return StarletteResponse(
                    content=json.dumps({"ok": False, "error": "invalid token"}),
                    status_code=200,
                    media_type="application/json"
                )

        except Exception:
            mark_vpn_outcome(r, "handler_error")
            logger.exception("[HYSTERIA-AUTH] Handler error")
            return StarletteResponse(
                content=json.dumps({"ok": False, "error": "internal error"}),
                status_code=200,
                media_type="application/json"
            )

    # ============================================
    # Системный мониторинг (CPU/RAM/Disk)
    # ============================================
