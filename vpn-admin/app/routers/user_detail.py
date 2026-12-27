"""Route group extracted from the legacy admin router: user_detail."""

from urllib.parse import urlencode

from app.routers._shared.admin import _admin_api_guard, _admin_page_allowed
from app.tariff_catalog import resolve_effective_device_limit
from app.tariff_catalog import resolve_subscription_tariff_name

from .shared import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Request,
    StarletteResponse,
    _admin_api_guard,
    _extract_hysteria_sub_token,
    _subscription_is_active,
    analyze_user_journey,
    db,
    format_log_event,
    logger,
    templates,
    trigger_xray_sync,
    usage_tracker,
)

HAPP_DEVICE_PAGE_SIZE = 50


def register(app):
    @app.get("/tg-users/{tg_id}", response_class=HTMLResponse)
    async def tg_user_detail(tg_id: int, r: Request, device_page: int = 1):
        if not _admin_page_allowed(r):
            return RedirectResponse(url="/", status_code=302)

        try:
            usage_by_id, activity_available, activity_sampled_at = await usage_tracker.current_snapshot()
        except Exception as exc:
            logger.warning("[USAGE] user detail activity unavailable: %s", type(exc).__name__)
            usage_by_id, activity_available, activity_sampled_at = {}, False, None

        async with db.connect() as d:
            cur = await d.execute(
                "SELECT tg_id, username, first_name, role, blocked_at, access_type, registered_at, "
                "subscription_expires_at, subscription_tariff_code, subscription_device_limit, "
                "subscription_unlimited_devices, subscription_bonus_devices, subscription_traffic_limit_bytes, "
                "subscription_traffic_used_bytes "
                "FROM tg_users WHERE tg_id=?",
                (tg_id,),
            )
            user_row = await cur.fetchone()
            if not user_row:
                return StarletteResponse(b"user not found", status_code=404, media_type="text/plain")

            user = dict(zip([desc[0] for desc in cur.description], user_row))
            user["is_blocked"] = bool(user.get("blocked_at"))
            user["is_premium"] = user.get("access_type") == "premium"
            user["subscription_active"] = _subscription_is_active(
                user.get("access_type"), user.get("blocked_at"), user.get("subscription_expires_at")
            )
            user["display_name"] = (
                f"@{str(user['username']).lstrip('@')}" if user.get("username")
                else user.get("first_name") or "пользователь без username"
            )
            user["device_limit"] = resolve_effective_device_limit(user)
            user["subscription_tariff_name"] = (
                resolve_subscription_tariff_name(user)
                if user["subscription_active"] or user.get("subscription_tariff_code")
                or user.get("subscription_device_limit") is not None
                or user.get("subscription_unlimited_devices")
                else None
            )
            user["subscription_traffic_used_bytes"] = int(
                user.get("subscription_traffic_used_bytes") or 0
            )
            user["created_at"] = user.get("registered_at")

            cur_clients = await d.execute(
                "SELECT id, name, type, ip_address, is_active, created_at, "
                "(type='multi' OR (type='hysteria' AND "
                "(config LIKE '%\"hysteria_sub_url\"%' OR config LIKE '%\"sub_token\"%' "
                "OR config LIKE 'http%'))) AS is_happ_subscription "
                "FROM clients WHERE tg_id=? ORDER BY created_at DESC, id DESC",
                (tg_id,),
            )
            client_rows = await cur_clients.fetchall()
            clients = [dict(zip([desc[0] for desc in cur_clients.description], row)) for row in client_rows]
            for client in clients:
                client["is_active"] = bool(client.get("is_active"))
                client["display_type"] = (
                    "Happ-подписка" if client.get("is_happ_subscription")
                    else "Hysteria 2" if client["type"] == "hysteria"
                    else "AmneziaWG 3.1" if client["type"] == "wireguard31"
                    else "AmneziaWG" if client["type"] == "wireguard"
                    else client["type"]
                )
                usage = usage_by_id.get(client["id"], {}) if activity_available and client["is_active"] else {}
                client["has_activity_data"] = bool(
                    activity_available and client["is_active"] and client["id"] in usage_by_id
                )
                client["active"] = bool(usage.get("online")) if client["has_activity_data"] else None
                client["ip"] = client.get("ip_address") or "—"
                client["rx"] = usage.get("rx", "—") if client["has_activity_data"] else "—"
                client["tx"] = usage.get("tx", "—") if client["has_activity_data"] else "—"
                seen = usage.get("last_seen_at")
                client["last_seen"] = (
                    seen.strftime("%Y-%m-%d %H:%M:%S") if hasattr(seen, "strftime")
                    else str(seen) if seen else "—"
                ) if client["has_activity_data"] else "—"

            device_count_row = await (await d.execute(
                "SELECT COUNT(*), COALESCE(SUM(CASE WHEN blocked_at IS NULL THEN 1 ELSE 0 END), 0) "
                "FROM happ_devices WHERE tg_id=?", (tg_id,)
            )).fetchone()
            happ_devices_total, happ_devices_used = map(int, device_count_row or (0, 0))
            happ_device_pages = max(
                1, (happ_devices_total + HAPP_DEVICE_PAGE_SIZE - 1) // HAPP_DEVICE_PAGE_SIZE
            )
            device_page = min(max(1, device_page), happ_device_pages)
            device_rows = await (await d.execute(
                "SELECT id, device_os, os_version, device_model, last_seen, blocked_at "
                "FROM happ_devices WHERE tg_id=? ORDER BY last_seen DESC, id DESC LIMIT ? OFFSET ?",
                (tg_id, HAPP_DEVICE_PAGE_SIZE, (device_page - 1) * HAPP_DEVICE_PAGE_SIZE),
            )).fetchall()
            happ_devices = [
                {
                    "id": int(row[0]), "device_os": row[1] or "—", "os_version": row[2] or "",
                    "device_model": row[3] or "—", "last_seen": row[4],
                    "last_seen_iso": row[4].isoformat() if hasattr(row[4], "isoformat") else "",
                    "last_seen_label": (
                        row[4].strftime("%d.%m.%Y %H:%M") if hasattr(row[4], "strftime")
                        else str(row[4] or "—")
                    ),
                    "blocked_at": row[5], "blocked": row[5] is not None,
                }
                for row in device_rows
            ]

            available_rows = await (await d.execute("""
                SELECT c.id, c.name, c.type, c.ip_address, c.tg_id, tu.username,
                       (c.type='multi' OR (c.type='hysteria' AND
                        (c.config LIKE '%\"hysteria_sub_url\"%' OR c.config LIKE '%\"sub_token\"%' OR c.config LIKE 'http%')))
                FROM clients c
                LEFT JOIN tg_users tu ON tu.tg_id = c.tg_id
                WHERE c.is_active = 1 AND (c.tg_id IS NULL OR c.tg_id < 0)
                ORDER BY c.type, c.name
            """)).fetchall()
            available_clients = [
                {
                    "id": row[0], "name": row[1], "type": row[2],
                    "display_type": "Happ-подписка" if row[6] else (
                        "Hysteria 2" if row[2] == "hysteria" else "AmneziaWG" if row[2] == "wireguard" else row[2]
                    ),
                    "ip": row[3] or "—", "owner_tg_id": row[4],
                    "owner": row[5] or "админский ключ",
                }
                for row in available_rows
            ]
            cur_logs = await d.execute(
                "SELECT action_type, payload, timestamp FROM user_actions "
                "WHERE tg_id=? AND NOT (action_type = 'callback' AND payload LIKE '[callback%') "
                "ORDER BY timestamp DESC LIMIT 500", (tg_id,)
            )
            logs = [
                {"action": row[0], "details": row[1], "timestamp": row[2]}
                for row in await cur_logs.fetchall()
            ]

        user_summary = analyze_user_journey(logs)
        timeline = [format_log_event(log, user.get("username") or "") for log in logs]
        recent_activity_keys = (
            sum(1 for client in clients if client.get("active")) if activity_available else None
        )
        user["recent_activity_keys"] = recent_activity_keys
        user["connection_label"] = (
            "есть недавняя активность" if recent_activity_keys
            else "недавней активности нет" if activity_available
            else "нет свежих данных"
        )
        sess = db.get_session(r)
        return templates.TemplateResponse(r, "tg_user_detail.html", {
            "request": r, "user": user, "clients": clients,
            "happ_devices": happ_devices, "happ_devices_used": happ_devices_used,
            "happ_devices_total": happ_devices_total,
            "happ_device_page": device_page, "happ_device_pages": happ_device_pages,
            "happ_device_previous_url": (
                f"/admin/tg-users/{tg_id}?" + urlencode({"device_page": device_page - 1})
            ) if device_page > 1 else None,
            "happ_device_next_url": (
                f"/admin/tg-users/{tg_id}?" + urlencode({"device_page": device_page + 1})
            ) if device_page < happ_device_pages else None,
            "activity_available": activity_available,
            "activity_sampled_at": activity_sampled_at.isoformat() if activity_sampled_at else None,
            "logs": logs, "timeline": timeline, "user_summary": user_summary,
            "available_clients": available_clients,
            "csrf_token": sess.get("csrf", "") if sess else "",
        })

    @app.post("/api/tg-users/{tg_id}/happ-devices/{device_id}/revoke")
    async def revoke_happ_device_admin(tg_id: int, device_id: int, r: Request):
        _, error = _admin_api_guard(r)
        if error:
            return error
        try:
            async with db._pool.acquire() as conn:
                row = await conn.fetchrow(
                    "UPDATE happ_devices SET blocked_at=COALESCE(blocked_at, NOW()) "
                    "WHERE id=$1 AND tg_id=$2 RETURNING id, blocked_at",
                    device_id, tg_id,
                )
            if row is None:
                return JSONResponse({"error": "устройство не найдено"}, status_code=404)
            return JSONResponse({
                "ok": True, "device_id": int(row["id"]), "blocked": True,
                "blocked_at": row["blocked_at"].isoformat() if row["blocked_at"] else None,
                "enforcement": "subscription_refresh", "active_tunnel_terminated": False,
            })
        except Exception as exc:
            logger.error("[ADMIN] Happ device revoke failed: %s", type(exc).__name__)
            return JSONResponse({"error": "не удалось отозвать устройство"}, status_code=500)

    @app.post("/api/tg-users/{tg_id}/happ-devices/{device_id}/restore")
    async def restore_happ_device_admin(tg_id: int, device_id: int, r: Request):
        _, error = _admin_api_guard(r)
        if error:
            return error
        try:
            async with db._pool.acquire() as conn:
                async with conn.transaction():
                    user_row = await conn.fetchrow(
                        "SELECT subscription_device_limit, subscription_unlimited_devices, "
                        "subscription_tariff_code, subscription_expires_at, blocked_at, subscription_bonus_devices "
                        "FROM tg_users WHERE tg_id=$1 FOR UPDATE",
                        tg_id,
                    )
                    if user_row is None:
                        return JSONResponse({"error": "пользователь не найден"}, status_code=404)
                    if user_row["blocked_at"] is not None:
                        return JSONResponse({"error": "пользователь заблокирован"}, status_code=403)
                    device = await conn.fetchrow(
                        "SELECT id, blocked_at FROM happ_devices WHERE id=$1 AND tg_id=$2 FOR UPDATE",
                        device_id, tg_id,
                    )
                    if device is None:
                        return JSONResponse({"error": "устройство не найдено"}, status_code=404)
                    if device["blocked_at"] is None:
                        return JSONResponse({
                            "ok": True, "device_id": device_id, "blocked": False,
                            "enforcement": "subscription_refresh",
                        })
                    limit = resolve_effective_device_limit(dict(user_row))
                    if limit is not None:
                        used = await conn.fetchval(
                            "SELECT COUNT(*) FROM happ_devices WHERE tg_id=$1 AND blocked_at IS NULL",
                            tg_id,
                        )
                        if int(used or 0) >= limit:
                            return JSONResponse({
                                "error": "достигнут лимит устройств", "device_limit": limit,
                            }, status_code=409)
                    await conn.execute(
                        "UPDATE happ_devices SET blocked_at=NULL WHERE id=$1 AND tg_id=$2",
                        device_id, tg_id,
                    )
            return JSONResponse({
                "ok": True, "device_id": device_id, "blocked": False,
                "enforcement": "subscription_refresh",
            })
        except Exception as exc:
            logger.error("[ADMIN] Happ device restore failed: %s", type(exc).__name__)
            return JSONResponse({"error": "не удалось восстановить устройство"}, status_code=500)

    @app.post("/api/users/{tg_id}/attach-client")
    async def attach_existing_client(tg_id: int, r: Request):
        """Привязывает созданный администратором активный ключ к Telegram-пользователю."""
        sess, error = _admin_api_guard(r)
        if error:
            return error

        try:
            body = await r.json()
            client_id = int(body.get("client_id"))
        except (TypeError, ValueError, AttributeError):
            return JSONResponse({"error": "выберите ключ"}, status_code=400)

        try:
            async with db.connect() as d:
                async with d.conn.transaction():
                    user_row = await d.conn.fetchrow(
                        "SELECT tg_id, sub_token FROM tg_users WHERE tg_id=$1 FOR UPDATE",
                        tg_id,
                    )
                    if not user_row:
                        return JSONResponse({"error": "пользователь не найден"}, status_code=404)

                    client_row = await d.conn.fetchrow(
                        """SELECT id, name, type, config, tg_id
                           FROM clients WHERE id=$1 AND is_active=1 FOR UPDATE""",
                        client_id,
                    )
                    if not client_row:
                        return JSONResponse({"error": "активный ключ не найден"}, status_code=404)

                    current_owner = client_row["tg_id"]
                    if current_owner == tg_id:
                        return JSONResponse({"message": "ключ уже привязан", "client_id": client_id})
                    if current_owner is not None and current_owner > 0:
                        return JSONResponse(
                            {"error": "ключ уже принадлежит другому пользователю"},
                            status_code=409,
                        )

                    if client_row["type"] == "hysteria":
                        sub_token = _extract_hysteria_sub_token(client_row["config"])
                        if not sub_token:
                            return JSONResponse(
                                {"error": "в Happ-подписке отсутствует токен подписки"},
                                status_code=409,
                            )

                        existing_hysteria = await d.conn.fetchrow(
                            """SELECT config FROM clients
                               WHERE tg_id=$1 AND type='hysteria' AND is_active=1 AND id<>$2
                               LIMIT 1""",
                            tg_id,
                            client_id,
                        )
                        existing_token = _extract_hysteria_sub_token(
                            existing_hysteria["config"] if existing_hysteria else ""
                        )
                        if existing_token and existing_token != sub_token:
                            return JSONResponse(
                                {"error": "у пользователя уже есть другая активная Happ-подписка"},
                                status_code=409,
                            )

                        if current_owner is not None and current_owner < 0:
                            await d.conn.execute(
                                "UPDATE tg_users SET sub_token=NULL WHERE tg_id=$1 AND sub_token=$2",
                                current_owner,
                                sub_token,
                            )
                        await d.conn.execute(
                            "UPDATE tg_users SET sub_token=$1 WHERE tg_id=$2",
                            sub_token,
                            tg_id,
                        )

                    await d.conn.execute(
                        "UPDATE clients SET tg_id=$1 WHERE id=$2",
                        tg_id,
                        client_id,
                    )
                    await d.conn.execute(
                        """INSERT INTO user_actions (tg_id, action_type, payload, timestamp)
                           VALUES ($1, 'existing_key_attached', $2, NOW())""",
                        tg_id,
                        f"client_id={client_id}; name={client_row['name']}; admin={sess.get('user_id', 'unknown')}",
                    )

            trigger_xray_sync()
            logger.info(
                "[USERS] Attached existing client id=%d to tg_id=%d",
                client_id,
                tg_id,
            )
            return JSONResponse({
                "message": f"ключ {client_row['name']} привязан",
                "client_id": client_id,
                "tg_id": tg_id,
            })
        except Exception as e:
            logger.error("[USERS] Attach existing client failed: %s", e, exc_info=True)
            return JSONResponse({"error": "не удалось привязать ключ"}, status_code=500)

    # ============================================
    # Hysteria2 HTTP Auth Endpoint
    # Проверяет подключение клиента по паролю из профиля
    # Hysteria отправляет POST с JSON: {"addr": "...", "auth": "...", "tx": ...}
    # Возвращает: {"ok": true, "id": "client_id"} или {"ok": false}
    # ============================================
