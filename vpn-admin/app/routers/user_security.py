"""Route group extracted from the legacy admin router: user_security."""

from urllib.parse import urlencode
from app.personal_lte import (
    lte_monthly_limit,
)
from app.routers._shared.subscriptions import _subscription_is_active
from app.routers._shared.admin import _admin_page_allowed

from .shared import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Request,
    StarletteResponse,
    _admin_api_guard,
    _delete_user_records,
    _safe_csv_cell,
    _subscription_is_active,
    analyze_user_journey,
    db,
    format_log_event,
    logger,
    protocols,
    secrets,
    send_single_window_notification,
    templates,
    trigger_xray_sync,
    usage_tracker,
)


def _awg_endpoint(config_text: str) -> tuple[str, int]:
    for raw_line in str(config_text or "").splitlines():
        line = raw_line.strip()
        if not line.lower().startswith("endpoint") or "=" not in line:
            continue
        endpoint = line.split("=", 1)[1].strip()
        if endpoint.startswith("[") and "]" in endpoint:
            host, _, port_text = endpoint[1:].partition("]")
            port_text = port_text.removeprefix(":")
        else:
            host, _, port_text = endpoint.rpartition(":")
        try:
            port = int(port_text)
        except (TypeError, ValueError):
            return endpoint.strip(), 0
        return host.strip(), port
    return "", 0


USER_PAGE_SIZE = 50
USER_EXPORT_LIMIT = 5000
USER_STATUSES = {"all", "online", "offline", "active", "banned", "has_access", "no_access"}


def _user_filter_sql(q: str, status: str, online_tg_ids=None, activity_available=True):
    conditions = []
    args = []
    if q:
        args.append(f"%{q}%")
        search = f"${len(args)}"
        conditions.append(
            f"(CAST(u.tg_id AS TEXT) LIKE {search} "
            f"OR COALESCE(u.username, '') ILIKE {search} "
            f"OR COALESCE(u.first_name, '') ILIKE {search} "
            f"OR EXISTS (SELECT 1 FROM clients c WHERE c.tg_id=u.tg_id AND "
            f"(CAST(c.id AS TEXT) LIKE {search} OR COALESCE(c.name, '') ILIKE {search})) "
            f"OR EXISTS (SELECT 1 FROM happ_devices h WHERE h.tg_id=u.tg_id AND "
            f"(CAST(h.id AS TEXT) LIKE {search} OR COALESCE(h.device_os, '') ILIKE {search} "
            f"OR COALESCE(h.device_model, '') ILIKE {search})) )"
        )

    if status == "banned":
        conditions.append("u.blocked_at IS NOT NULL")
    elif status == "active":
        conditions.append("u.blocked_at IS NULL")
    elif status == "has_access":
        conditions.append(
            "u.blocked_at IS NULL AND u.access_type IN ('trial', 'premium') "
            "AND (u.subscription_expires_at IS NULL "
            "OR u.subscription_expires_at > CURRENT_TIMESTAMP)"
        )
    elif status == "no_access":
        conditions.append(
            "(u.blocked_at IS NOT NULL OR COALESCE(u.access_type, '') NOT IN ('trial', 'premium') "
            "OR (u.subscription_expires_at IS NOT NULL "
            "AND u.subscription_expires_at <= CURRENT_TIMESTAMP))"
        )
    elif status in {"online", "offline"}:
        if not activity_available:
            conditions.append("1=0")
        else:
            conditions.append("u.blocked_at IS NULL")
            online_tg_ids = sorted(set(online_tg_ids or ()))
            if status == "online":
                if not online_tg_ids:
                    conditions.append("1=0")
                else:
                    first = len(args) + 1
                    conditions.append(
                        "u.tg_id IN (" + ", ".join(
                            f"${index}" for index in range(first, first + len(online_tg_ids))
                        ) + ")"
                    )
                    args.extend(online_tg_ids)
            elif online_tg_ids:
                first = len(args) + 1
                conditions.append(
                    "u.tg_id NOT IN (" + ", ".join(
                        f"${index}" for index in range(first, first + len(online_tg_ids))
                    ) + ")"
                )
                args.extend(online_tg_ids)

    return (" WHERE " + " AND ".join(conditions) if conditions else ""), tuple(args)


def register(app):
    # ============================================
    # Управление пользователями (Users Management)
    # ============================================

    @app.get("/users/export.csv")
    async def export_users_csv(r: Request, q: str = "", status: str = "all"):
        if not db.check_auth(r):
            return StarletteResponse(b"unauthorized", status_code=401)

        query_text = q.strip()[:100]
        query_text = query_text[1:] if query_text.startswith("@") else query_text
        status = status if status in USER_STATUSES else "all"
        online_tg_ids = set()
        activity_available = False
        if status in {"online", "offline"}:
            try:
                usage_by_id, activity_available, _sampled_at = await usage_tracker.current_snapshot()
            except Exception as exc:
                logger.warning("[USERS] export activity unavailable: %s", type(exc).__name__)
                usage_by_id = {}
            if activity_available:
                async with db.connect() as d:
                    client_rows = await (await d.execute(
                        "SELECT id, tg_id FROM clients WHERE is_active=1 AND tg_id IS NOT NULL"
                    )).fetchall()
                online_tg_ids = {
                    tg_id for client_id, tg_id in client_rows
                    if usage_by_id.get(client_id, {}).get("online")
                }

        where, args = _user_filter_sql(
            query_text, status, online_tg_ids, activity_available
        )
        async with db.connect() as d:
            rows = await (await d.execute(
                "SELECT u.tg_id, u.username, u.first_name, u.blocked_at, u.role, "
                "u.access_type, u.subscription_expires_at, u.registered_at, u.last_activity "
                "FROM tg_users u" + where +
                " ORDER BY u.registered_at DESC NULLS LAST, u.tg_id DESC LIMIT $" +
                str(len(args) + 1),
                args + (USER_EXPORT_LIMIT + 1,),
            )).fetchall()

        import csv
        import io

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "Telegram ID", "Username", "Имя", "Роль", "Подписка", "Состояние",
            "Регистрация", "Последняя активность",
        ])
        if status in {"online", "offline"} and not activity_available:
            writer.writerow(["Фильтр активности недоступен: нет свежего среза данных."])
        for row in rows[:USER_EXPORT_LIMIT]:
            tg_id, username, first_name, blocked_at, role, access_type, expires_at, registered_at, last_activity = row
            access_label = (
                "премиум" if access_type == "premium"
                else "пробный" if access_type == "trial"
                else "нет подписки"
            )
            writer.writerow([_safe_csv_cell(value) for value in (
                tg_id, username, first_name, role or "user", access_label,
                "заблокирован" if blocked_at is not None else "активен", registered_at, last_activity,
            )])
        if len(rows) > USER_EXPORT_LIMIT:
            writer.writerow([f"Экспорт ограничен {USER_EXPORT_LIMIT:,} пользователями; уточните фильтр."])

        return StarletteResponse(
            content="\ufeff" + output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="users_export.csv"'},
        )

    @app.get("/users", response_class=HTMLResponse)
    async def users_page(r: Request, q: str = "", status: str = "all", page: int = 1):
        if not _admin_page_allowed(r):
            return RedirectResponse(url="/", status_code=302)
        admin_session = db.get_session(r) or {}
        read_only_support = admin_session.get("role") == "support"
        query_text = q.strip()[:100]
        query_text = query_text[1:] if query_text.startswith("@") else query_text
        status = status if status in USER_STATUSES else "all"
        page = max(1, page)
        try:
            usage_by_id, usage_available, usage_sampled_at = await usage_tracker.current_snapshot()
        except Exception as exc:
            logger.warning("[USERS] current activity unavailable: %s", type(exc).__name__)
            usage_by_id, usage_available, usage_sampled_at = {}, False, None

        async with db.connect() as d:
            client_rows = await (await d.execute(
                "SELECT id, tg_id FROM clients WHERE is_active=1 AND tg_id IS NOT NULL"
            )).fetchall()
            online_tg_ids = {
                tg_id for client_id, tg_id in client_rows
                if usage_available and usage_by_id.get(client_id, {}).get("online")
            }
            where, args = _user_filter_sql(
                query_text, status, online_tg_ids, usage_available
            )
            count_row = await (await d.execute(
                "SELECT COUNT(*) FROM tg_users u" + where, args
            )).fetchone()
            total_count = int(count_row[0] or 0) if count_row else 0
            total_pages = max(1, (total_count + USER_PAGE_SIZE - 1) // USER_PAGE_SIZE)
            page = min(page, total_pages)
            limit_index = len(args) + 1
            query = """
                SELECT u.tg_id, u.username, u.first_name, u.blocked_at, u.failed_attempts,
                       u.role, u.lang, u.registered_at, u.access_type,
                       u.subscription_expires_at, u.last_activity,
                       COALESCE(c.keys_count, 0) AS keys_count
                FROM tg_users u
                LEFT JOIN (
                    SELECT tg_id, COUNT(*) AS keys_count FROM clients GROUP BY tg_id
                ) c ON c.tg_id = u.tg_id
            """
            rows = await (await d.execute(
                query + where + " ORDER BY u.registered_at DESC NULLS LAST, u.tg_id DESC "
                f"LIMIT ${limit_index} OFFSET ${limit_index + 1}",
                args + (USER_PAGE_SIZE, (page - 1) * USER_PAGE_SIZE),
            )).fetchall()

            online_by_user = {}
            last_seen_by_user = {}
            lte_month_by_user = {}
            if usage_available:
                for client_id, client_tg_id in client_rows:
                    usage = usage_by_id.get(client_id, {})
                    lte_month_by_user[client_tg_id] = (
                        lte_month_by_user.get(client_tg_id, 0)
                        + int(usage.get("lte_month_bytes", 0) or 0)
                    )
                    if usage.get("online"):
                        online_by_user[client_tg_id] = online_by_user.get(client_tg_id, 0) + 1
                    seen = usage.get("last_seen_at")
                    if seen and (
                        client_tg_id not in last_seen_by_user
                        or seen > last_seen_by_user[client_tg_id]
                    ):
                        last_seen_by_user[client_tg_id] = seen

            action_rows = []
            if not read_only_support and rows:
                action_rows = await (await d.execute(
                    "SELECT tg_id, action_type, payload, timestamp FROM ("
                    "SELECT tg_id, action_type, payload, timestamp, "
                    "ROW_NUMBER() OVER (PARTITION BY tg_id ORDER BY timestamp DESC, id DESC) AS user_action_rank "
                    "FROM user_actions WHERE tg_id IN (" + ",".join(f"${i}" for i in range(1, len(rows) + 1)) + ") "
                    "AND NOT (action_type = 'callback' AND payload LIKE '[callback%')"
                    ") recent_actions WHERE user_action_rank <= 15 "
                    "ORDER BY timestamp DESC, user_action_rank ASC",
                    tuple(row[0] for row in rows),
                )).fetchall()
            actions_by_user = {}
            for action_row in action_rows:
                action_tg_id = action_row[0]
                if action_tg_id not in actions_by_user:
                    actions_by_user[action_tg_id] = []
                if len(actions_by_user[action_tg_id]) < 15:
                    actions_by_user[action_tg_id].append({
                        "action_type": action_row[1], "payload": action_row[2],
                        "timestamp": action_row[3],
                    })

            users = []
            for row in rows:
                access_type = row[8] or "none"
                user_actions = actions_by_user.get(row[0], [])
                journey = (
                    {"stage": "подписка", "description": "проверка статуса доступа"}
                    if read_only_support else analyze_user_journey(user_actions)
                )
                recent_activity_keys = online_by_user.get(row[0], 0) if usage_available else None
                last_action = (
                    format_log_event(user_actions[0], row[1] or "")
                    if user_actions and not read_only_support else None
                )
                users.append({
                    "tg_id": row[0], "username": row[1] or "", "first_name": row[2] or "",
                    "blocked_at": row[3], "is_blocked": row[3] is not None,
                    "failed_attempts": row[4] or 0, "role": row[5] or "user", "lang": row[6] or "ru",
                    "registered_at": row[7], "access_type": access_type,
                    "is_premium": access_type == "premium",
                    "has_access": _subscription_is_active(access_type, row[3], row[9]),
                    "subscription_end": row[9],
                    "last_activity": row[10] or (last_action or {}).get("timestamp"),
                    "keys_count": row[11] or 0, "recent_activity_keys": recent_activity_keys,
                    "lte_month_usage_bytes": lte_month_by_user.get(row[0]) if usage_available else None,
                    "lte_month_policy_bytes": lte_monthly_limit(access_type), "journey": journey,
                    "last_action": last_action, "last_seen": last_seen_by_user.get(row[0]) if usage_available else None,
                    "activity_label": (
                        "есть недавняя активность" if recent_activity_keys
                        else "недавней активности нет" if usage_available
                        else "нет свежих данных"
                    ),
                })

            total = (await (await d.execute("SELECT COUNT(*) FROM tg_users")).fetchone())[0]
            access_rows = await (await d.execute(
                "SELECT access_type, blocked_at, subscription_expires_at FROM tg_users"
            )).fetchall()
            active = sum(_subscription_is_active(*row) for row in access_rows)
            banned = (await (await d.execute(
                "SELECT COUNT(*) FROM tg_users WHERE blocked_at IS NOT NULL"
            )).fetchone())[0]

        filter_params = {}
        if query_text:
            filter_params["q"] = query_text
        if status != "all":
            filter_params["status"] = status
        sess = db.get_session(r)
        return templates.TemplateResponse(r, "users.html", {
            "request": r, "users": users,
            "stats": {"total": total, "active": active, "banned": banned},
            "search_query": query_text, "status_filter": status,
            "can_manage_users": not read_only_support,
            "csrf_token": sess.get("csrf", "") if sess else "",
            "total_count": total_count, "page": page, "total_pages": total_pages,
            "activity_available": usage_available,
            "activity_sampled_at": usage_sampled_at.isoformat() if usage_sampled_at else None,
            "activity_filter_unavailable": status in {"online", "offline"} and not usage_available,
            "export_url": "/admin/users/export.csv?" + urlencode(filter_params),
            "previous_page_url": "/admin/users?" + urlencode({**filter_params, "page": page - 1}) if page > 1 else None,
            "next_page_url": "/admin/users?" + urlencode({**filter_params, "page": page + 1}) if page < total_pages else None,
        })

    @app.post("/api/users/{tg_id}/unblock")
    async def unblock_user_api(tg_id: int, r: Request):
        """API: разблокировка пользователя + уведомление через Telegram"""
        _, error = _admin_api_guard(r)
        if error:
            return error

        try:
            async with db.connect() as d:
                # Проверяем существование пользователя
                user_row = await (await d.execute(
                    "SELECT tg_id, username, blocked_at FROM tg_users WHERE tg_id=?", (tg_id,)
                )).fetchone()

                if not user_row:
                    return JSONResponse({"error": "User not found"}, status_code=404)

                if not user_row[2]:  # blocked_at is NULL
                    return JSONResponse({"error": "User is not blocked"}, status_code=400)

                # Разблокируем
                await d.execute(
                    "UPDATE tg_users SET blocked_at = NULL, failed_attempts = 0 WHERE tg_id = ?",
                    (tg_id,)
                )
                await d.commit()
                trigger_xray_sync()

            try:
                notified = await send_single_window_notification(
                    tg_id,
                    "вы разблокированы. введите ваш ключ заново.",
                )
                if notified:
                    logger.info(f"[USERS] Sent unblock notification to tg_id={tg_id}")
            except Exception as notify_err:
                logger.warning(f"[USERS] Could not send Telegram notification: {notify_err}")

            username = user_row[1] or str(tg_id)
            logger.info(f"[USERS] Unblocked user @{username} (tg_id={tg_id})")
            return JSONResponse({"message": f"пользователь @{username} разблокирован", "tg_id": tg_id})

        except Exception as e:
            logger.error(f"[USERS] Unblock error: {e}")
            return JSONResponse({"error": "Internal server error"}, status_code=500)

    @app.post("/api/users/{tg_id}/ban")
    async def ban_user_api(tg_id: int, r: Request):
        """API: блокировка пользователя"""
        _, error = _admin_api_guard(r)
        if error:
            return error

        try:
            from datetime import datetime as dt
            from app import awg_quota, mtproxy

            async with db.connect() as d:
                user_row = await (await d.execute(
                    "SELECT tg_id, username FROM tg_users WHERE tg_id=?", (tg_id,)
                )).fetchone()

                if not user_row:
                    return JSONResponse({"error": "User not found"}, status_code=404)

                proxy_rows = await (await d.execute(
                    "SELECT id FROM proxy_plans WHERE tg_id=? AND status='active' ORDER BY id",
                    (tg_id,),
                )).fetchall()
                awg_rows = await (await d.execute(
                    "SELECT id FROM awg_plans WHERE tg_id=? AND status='active' ORDER BY id",
                    (tg_id,),
                )).fetchall()

            for (plan_id,) in proxy_rows:
                try:
                    await mtproxy.revoke_plan(db, int(plan_id), reason="admin-ban")
                except Exception as revoke_error:
                    logger.warning("[USERS] Failed to revoke proxy plan %s on ban tg_id=%d: %s", plan_id, tg_id, revoke_error)
            for (plan_id,) in awg_rows:
                try:
                    await awg_quota.revoke_awg_plan(db, int(plan_id), reason="admin-ban")
                except Exception as revoke_error:
                    logger.warning("[USERS] Failed to revoke awg plan %s on ban tg_id=%d: %s", plan_id, tg_id, revoke_error)

            async with db.connect() as d:
                clients = await (await d.execute(
                    "SELECT client_pubkey, type, config FROM clients WHERE tg_id=? AND is_active=1",
                    (tg_id,),
                )).fetchall()
                for row in clients:
                    pubkey = row[0]
                    client_type = row[1]
                    config_text = row[2] if len(row) > 2 else ""
                    if client_type in ("wireguard", "wireguard31", "multi") and pubkey:
                        parsed_host, parsed_port = _awg_endpoint(str(config_text or ""))
                        if parsed_host and parsed_port:
                            try:
                                await protocols.remove_awg_peer(pubkey.strip(), port=parsed_port, host=parsed_host)
                            except Exception as exc:
                                logger.warning("[USER SEC] Failed to remove remote AWG peer %s: %s", pubkey[:8], type(exc).__name__)
                        for port in (51820, 51821, 51822, 51823):
                            try:
                                await protocols.remove_awg_peer(pubkey.strip(), port=port)
                            except Exception as exc:
                                logger.warning("[USER SEC] Failed to remove AWG peer %s@%s: %s", pubkey[:8], port, type(exc).__name__)

                blocked_ts = dt.now().strftime("%Y-%m-%d %H:%M:%S")
                await d.execute(
                    "UPDATE tg_users SET blocked_at = ? WHERE tg_id = ?",
                    (blocked_ts, tg_id)
                )
                await d.execute(
                    "UPDATE clients SET is_active = 0 WHERE tg_id = ?",
                    (tg_id,)
                )
                try:
                    await d.execute(
                        "DELETE FROM tg_app_sessions WHERE tg_id = ?",
                        (tg_id,)
                    )
                except Exception:
                    pass
                await d.commit()
                trigger_xray_sync()

            username = user_row[1] or str(tg_id)
            logger.info(f"[USERS] Banned user @{username} (tg_id={tg_id})")
            return JSONResponse({"message": f"пользователь @{username} забанен", "tg_id": tg_id})

        except Exception as e:
            logger.error(f"[USERS] Ban error: {e}")
            return JSONResponse({"error": "Internal server error"}, status_code=500)

    @app.post("/api/users/{tg_id}/reset-keys")
    async def reset_keys_api(tg_id: int, r: Request):
        """API: сброс всех ключей пользователя"""
        _, error = _admin_api_guard(r)
        if error:
            return error

        try:
            async with db.connect() as d:
                user_row = await (await d.execute(
                    "SELECT tg_id, username FROM tg_users WHERE tg_id=?", (tg_id,)
                )).fetchone()

                if not user_row:
                    return JSONResponse({"error": "User not found"}, status_code=404)

                # Получаем все активные клиенты пользователя
                clients = await (await d.execute(
                    "SELECT id, name, type, client_pubkey, config FROM clients WHERE tg_id=? AND is_active=1",
                    (tg_id,)
                )).fetchall()

                deleted_count = 0
                for client in clients:
                    client_id, name, ctype, pubkey = client[:4]
                    config_text = client[4] if len(client) > 4 else ""

                    # Удаляем AWG peer если есть pubkey
                    if ctype in ("wireguard", "wireguard31", "multi") and pubkey:
                        parsed_host, parsed_port = _awg_endpoint(str(config_text or ""))
                        if parsed_host and parsed_port:
                            try:
                                await protocols.remove_awg_peer(pubkey.strip(), port=parsed_port, host=parsed_host)
                            except Exception as exc:
                                logger.warning("[USER SEC] Failed to remove remote AWG peer %s: %s", pubkey[:8], type(exc).__name__)
                        for port in [51820, 51821, 51822, 51823]:
                            try:
                                await protocols.remove_awg_peer(pubkey.strip(), port=port)
                            except Exception as exc:
                                logger.warning("[USER SEC] Failed to remove AWG peer %s@%s: %s", pubkey[:8], port, type(exc).__name__)

                    # Удаляем клиента из БД
                    await d.execute("DELETE FROM clients WHERE id=?", (client_id,))
                    deleted_count += 1

                new_sub_token = secrets.token_urlsafe(32)
                await d.execute(
                    "UPDATE tg_users SET sub_token=? WHERE tg_id=?",
                    (new_sub_token, tg_id),
                )
                try:
                    await d.execute("DELETE FROM happ_devices WHERE tg_id=?", (tg_id,))
                except Exception as exc:
                    logger.warning("[USER SEC] Failed to clear happ_devices: %s", type(exc).__name__)
                try:
                    await d.execute("DELETE FROM deytt_app_devices WHERE tg_id=?", (tg_id,))
                except Exception as exc:
                    logger.warning("[USER SEC] Failed to clear deytt_app_devices: %s", type(exc).__name__)
                try:
                    await d.execute("DELETE FROM tg_app_sessions WHERE tg_id=?", (tg_id,))
                except Exception as exc:
                    logger.warning("[USER SEC] Failed to clear tg_app_sessions: %s", type(exc).__name__)

                await d.commit()
                trigger_xray_sync()

            username = user_row[1] or str(tg_id)
            logger.info(f"[USERS] Reset keys for @{username} (tg_id={tg_id}): deleted {deleted_count} clients")
            return JSONResponse({
                "message": f"сброшено {deleted_count} ключей для @{username}",
                "tg_id": tg_id,
                "deleted_count": deleted_count
            })

        except Exception as e:
            logger.error(f"[USERS] Reset keys error: {e}")
            return JSONResponse({"error": "Internal server error"}, status_code=500)

    # --- Forget User (полный сброс пользователя) ---
    @app.post("/api/tg-users/{tg_id}/forget")
    async def forget_user_api(r: Request, tg_id: int):
        """Полностью 'забывает' пользователя: сбрасывает FSM, удаляет ключи, очищает статус."""
        sess, error = _admin_api_guard(r)
        if error:
            return error

        try:
            from app import awg_quota, mtproxy

            async with db.connect() as d:
                user_row = await (await d.execute(
                    "SELECT username FROM tg_users WHERE tg_id = ?", (tg_id,)
                )).fetchone()
                if not user_row:
                    return JSONResponse({"error": "User not found"}, status_code=404)

                proxy_rows = await (await d.execute(
                    "SELECT id FROM proxy_plans WHERE tg_id=? AND status='active' ORDER BY id",
                    (tg_id,),
                )).fetchall()
                awg_rows = await (await d.execute(
                    "SELECT id FROM awg_plans WHERE tg_id=? AND status='active' ORDER BY id",
                    (tg_id,),
                )).fetchall()

            for (plan_id,) in proxy_rows:
                try:
                    await mtproxy.revoke_plan(db, int(plan_id), reason="admin-forget")
                except Exception as revoke_error:
                    logger.warning(
                        "[USERS] Failed to revoke proxy plan %s for tg_id=%d: %s",
                        plan_id, tg_id, revoke_error,
                    )
            for (plan_id,) in awg_rows:
                try:
                    await awg_quota.revoke_awg_plan(db, int(plan_id), reason="admin-forget")
                except Exception as revoke_error:
                    logger.warning(
                        "[USERS] Failed to revoke awg plan %s for tg_id=%d: %s",
                        plan_id, tg_id, revoke_error,
                    )

            async with db.connect() as d:
                clients = await (await d.execute(
                    "SELECT client_pubkey, type, config FROM clients WHERE tg_id=?",
                    (tg_id,),
                )).fetchall()
                for row in clients:
                    pubkey = row[0]
                    client_type = row[1]
                    config_text = row[2] if len(row) > 2 else ""
                    if client_type in ("wireguard", "wireguard31", "multi") and pubkey:
                        parsed_host, parsed_port = _awg_endpoint(str(config_text or ""))
                        if parsed_host and parsed_port:
                            try:
                                await protocols.remove_awg_peer(pubkey.strip(), port=parsed_port, host=parsed_host)
                            except Exception as remove_error:
                                logger.warning(
                                    "[USERS] Failed to remove peer for tg_id=%d on %s:%d: %s",
                                    tg_id,
                                    parsed_host,
                                    parsed_port,
                                    remove_error,
                                )
                        for port in (51820, 51821, 51822, 51823):
                            try:
                                await protocols.remove_awg_peer(pubkey.strip(), port=port)
                            except Exception as remove_error:
                                logger.warning(
                                    "[USERS] Failed to remove peer for tg_id=%d on port=%d: %s",
                                    tg_id,
                                    port,
                                    remove_error,
                                )

                await _delete_user_records(d, tg_id)
                await d.commit()

            trigger_xray_sync()
            username = user_row[0] or str(tg_id)

            logger.info(f"[USERS] Forgot user @{username} (tg_id={tg_id})")
            return JSONResponse({
                "success": True,
                "message": f"пользователь @{username} забыт",
                "tg_id": tg_id
            })

        except Exception as e:
            logger.error(f"[USERS] Forget user error: {e}")
            return JSONResponse({"error": "Internal server error"}, status_code=500)

