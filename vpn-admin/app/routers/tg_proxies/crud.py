from app.routers.shared import (
    JSONResponse,
    Request,
    _admin_api_guard,
    datetime,
    settings,
    timezone,
)
from .common import (
    GB,
    MAX_PROXY_PER_USER,
    PROXY_SELECT,
    _proxy_row_to_dict,
    db,
    logger,
    mtproxy,
    timedelta,
)


def register(app):
    @app.post("/api/tg-proxies")
    async def create_tg_proxy(r: Request):
        """Создать персональный ключ: секрет + деплой на узел из реестра."""
        sess, error = _admin_api_guard(r)
        if error:
            return error

        body = await r.json()
        try:
            tg_id = int(body.get("tg_id"))
        except (TypeError, ValueError):
            return JSONResponse(
                {"error": "нужен числовой tg_id пользователя"}, status_code=400
            )
        if not 1 <= tg_id < 2**63:
            return JSONResponse({"error": "некорректный tg_id"}, status_code=400)

        mode = str(body.get("mode") or "tls")
        if mode not in mtproxy.VALID_MODES:
            return JSONResponse(
                {"error": "режим: tls, secure или classic"}, status_code=400
            )
        try:
            max_conns = int(body.get("max_conns") or settings.mtproxy_default_max_conns)
        except (TypeError, ValueError):
            return JSONResponse(
                {"error": "лимит подключений — целое число"}, status_code=400
            )
        if not 1 <= max_conns <= 512:
            return JSONResponse({"error": "лимит подключений: 1–512"}, status_code=400)
        try:
            quota_gb = float(body.get("quota_gb") or 0)
        except (TypeError, ValueError):
            return JSONResponse({"error": "квота — число в ГБ"}, status_code=400)
        if not 0 <= quota_gb <= 100_000:
            return JSONResponse({"error": "квота вне диапазона"}, status_code=400)
        try:
            expires_days = int(body.get("expires_days") or 0)
        except (TypeError, ValueError):
            return JSONResponse(
                {"error": "срок — целое число дней (0 = бессрочно)"}, status_code=400
            )
        if not 0 <= expires_days <= 3650:
            return JSONResponse(
                {"error": "срок действия: 0–3650 дней"}, status_code=400
            )
        note = str(body.get("note") or "").strip()[:255]

        async with db.connect() as d:
            user = await (
                await d.execute("SELECT tg_id FROM tg_users WHERE tg_id=?", (tg_id,))
            ).fetchone()
            if not user:
                return JSONResponse(
                    {"error": "пользователь не найден в базе бота"}, status_code=404
                )
            active_count = await (
                await d.execute(
                    "SELECT COUNT(*) FROM tg_proxies WHERE tg_id=? AND status='active'",
                    (tg_id,),
                )
            ).fetchone()
            if int(active_count[0]) >= MAX_PROXY_PER_USER:
                return JSONResponse(
                    {"error": f"на пользователя уже {active_count[0]} активных ключей"},
                    status_code=409,
                )

            server_row = await (
                await d.execute(
                    "SELECT id, COALESCE(mtproxy_endpoint, ''), COALESCE(mtproxy_port, 443), "
                    "COALESCE(mtproxy_tls_domain, ''), COALESCE(mtproxy_enabled, FALSE), mtproxy_installed_at "
                    "FROM servers WHERE id=?",
                    # asyncpg не принимает строку для int-колонки (FormData везде отдаёт строки)
                    (int(body["server_id"]),)
                    if str(body.get("server_id") or "").isdigit()
                    else (0,),
                )
            ).fetchone()
            if not server_row or not bool(server_row[4]):
                return JSONResponse(
                    {"error": "узел не найден или прокси на нём не включён"},
                    status_code=400,
                )
            endpoint = server_row[1]
            # endpoint по умолчанию: публичный domain/host сервера из реестра
            if not endpoint:
                full = await (
                    await d.execute(
                        "SELECT COALESCE(domain, ''), COALESCE(host, '') FROM servers WHERE id=?",
                        (server_row[0],),
                    )
                ).fetchone()
                endpoint = full[0] or full[1]
            if not endpoint:
                return JSONResponse(
                    {"error": "узлу нужен публичный endpoint (домен или IP)"},
                    status_code=400,
                )
            tls_domain = server_row[3] or settings.mtproxy_default_tls_domain
            if mode == "tls" and not tls_domain:
                return JSONResponse(
                    {
                        "error": "на узле не задан fake-TLS домен: выберите secure-режим или настройте узел"
                    },
                    status_code=400,
                )
            if mode == "classic" and tls_domain:
                # с TLS-доменами демон отключает raw-режим: классические ссылки
                # здесь физически не проходят (bad secret на handshake)
                return JSONResponse(
                    {
                        "error": "на узле включён fake-TLS: raw (classic) ссылки не работают — выберите tls или secure"
                    },
                    status_code=400,
                )

            expires_at = (
                datetime.now(timezone.utc).replace(tzinfo=None)
                + timedelta(days=expires_days)
                if expires_days
                else None
            )
            secret = mtproxy.generate_secret()
            try:
                name = mtproxy.generate_proxy_name(tg_id)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)

            try:
                async with d.transaction():
                    await d.execute(
                        "INSERT INTO tg_proxies (tg_id, name, server_id, endpoint, port, secret_hex, "
                        "tls_domain, mode, max_conns, quota_bytes, expires_at, note) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            tg_id,
                            name,
                            server_row[0],
                            endpoint,
                            int(server_row[2]),
                            secret,
                            tls_domain if mode == "tls" else "",
                            mode,
                            max_conns,
                            int(quota_gb * GB),
                            expires_at,
                            note,
                        ),
                    )
                    row = await (
                        await d.execute(
                            PROXY_SELECT + "WHERE p.name=?",
                            (name,),
                        )
                    ).fetchone()
                    deploy = await mtproxy.sync_server_in_transaction(
                        d, int(server_row[0])
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "[TG-PROXIES] create deploy failed server_id=%s: %s",
                    server_row[0], exc,
                )
                return JSONResponse(
                    {"error": "узел не подтвердил создание ключа"}, status_code=502
                )

        item = _proxy_row_to_dict(
            row,
            mtproxy.build_proxy_link(row[5], row[6], row[7], row[8], row[9]),
            mtproxy.build_proxy_link(row[5], row[6], row[7], row[8], row[9], tme=True),
        )
        logger.warning(
            "[TG-PROXIES] created name=%s tg_id=%s server_id=%s by admin_id=%s",
            name,
            tg_id,
            server_row[0],
            sess.get("user_id", "unknown"),
        )
        return JSONResponse(
            {"ok": True, "proxy": item, "deploy": deploy}, status_code=201
        )

    @app.post("/api/tg-proxies/{proxy_id}/revoke")
    async def revoke_tg_proxy(proxy_id: int, r: Request):
        """Деактивировать ключ: секрет исключается из конфига узлов."""
        sess, error = _admin_api_guard(r)
        if error:
            return error
        async with db.connect() as d:
            row = await (
                await d.execute(
                    "SELECT server_id, status FROM tg_proxies WHERE id=?", (proxy_id,)
                )
            ).fetchone()
            if not row:
                return JSONResponse({"error": "ключ не найден"}, status_code=404)
            if row[1] != "active":
                return JSONResponse({"error": "ключ уже отозван"}, status_code=409)
            server_id = int(row[0]) if row[0] else None
            try:
                async with d.transaction():
                    await d.execute(
                        "UPDATE tg_proxies SET status='revoked', revoked_at=NOW(), curr_connects=0, "
                        "updated_at=NOW() WHERE id=?",
                        (proxy_id,),
                    )
                    deploy = (
                        await mtproxy.sync_server_in_transaction(d, server_id)
                        if server_id else {"changed": False}
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("[TG-PROXIES] revoke deploy failed id=%s: %s", proxy_id, exc)
                return JSONResponse(
                    {"error": "узел не подтвердил отзыв ключа"}, status_code=502
                )
        logger.warning(
            "[TG-PROXIES] revoked id=%s by admin_id=%s",
            proxy_id,
            sess.get("user_id", "unknown"),
        )
        return JSONResponse({"ok": True, "message": "ключ отозван", "deploy": deploy})

    @app.post("/api/tg-proxies/{proxy_id}/restore")
    async def restore_tg_proxy(proxy_id: int, r: Request):
        """Вернуть отозванный ключ (тот же секрет) в раздачу."""
        sess, error = _admin_api_guard(r)
        if error:
            return error
        async with db.connect() as d:
            row = await (
                await d.execute(
                    "SELECT p.server_id, p.status, p.expires_at, p.plan_id, "
                    "COALESCE(pl.status, 'missing') FROM tg_proxies p "
                    "LEFT JOIN proxy_plans pl ON pl.id=p.plan_id WHERE p.id=?",
                    (proxy_id,),
                )
            ).fetchone()
            if not row:
                return JSONResponse({"error": "ключ не найден"}, status_code=404)
            if row[1] == "active":
                return JSONResponse({"error": "ключ уже активен"}, status_code=409)
            if row[2] and row[2] < datetime.now(timezone.utc).replace(tzinfo=None):
                return JSONResponse(
                    {"error": "срок ключа истёк — выдайте новый"}, status_code=409
                )
            if row[3] is not None and row[4] != "active":
                return JSONResponse(
                    {"error": "родительский план не активен — выдайте новый план"},
                    status_code=409,
                )
            server_id = int(row[0]) if row[0] else None
            try:
                async with d.transaction():
                    await d.execute(
                        "UPDATE tg_proxies SET status='active', revoked_at=NULL, updated_at=NOW() WHERE id=?",
                        (proxy_id,),
                    )
                    deploy = (
                        await mtproxy.sync_server_in_transaction(d, server_id)
                        if server_id else {"changed": False}
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("[TG-PROXIES] restore deploy failed id=%s: %s", proxy_id, exc)
                return JSONResponse(
                    {"error": "узел не подтвердил восстановление ключа"}, status_code=502
                )
        logger.warning(
            "[TG-PROXIES] restored id=%s by admin_id=%s",
            proxy_id,
            sess.get("user_id", "unknown"),
        )
        return JSONResponse(
            {"ok": True, "message": "ключ восстановлен", "deploy": deploy}
        )

    @app.delete("/api/tg-proxies/{proxy_id}")
    async def delete_tg_proxy(proxy_id: int, r: Request):
        """Полностью удалить ключ и его счётчики."""
        sess, error = _admin_api_guard(r)
        if error:
            return error
        async with db.connect() as d:
            try:
                async with d.transaction():
                    row = await (
                        await d.execute(
                            "DELETE FROM tg_proxies WHERE id=? RETURNING server_id, status, name",
                            (proxy_id,),
                        )
                    ).fetchone()
                    if not row:
                        return JSONResponse({"error": "ключ не найден"}, status_code=404)
                    deploy = None
                    if row[1] == "active" and row[0]:
                        deploy = await mtproxy.sync_server_in_transaction(d, int(row[0]))
            except Exception as exc:  # noqa: BLE001
                logger.warning("[TG-PROXIES] delete deploy failed id=%s: %s", proxy_id, exc)
                return JSONResponse(
                    {"error": "узел не подтвердил удаление ключа"}, status_code=502
                )
        logger.warning(
            "[TG-PROXIES] deleted name=%s by admin_id=%s",
            row[2],
            sess.get("user_id", "unknown"),
        )
        return JSONResponse({"ok": True, "message": "ключ удалён", "deploy": deploy})

    @app.put("/api/tg-proxies/{proxy_id}")
    async def update_tg_proxy(proxy_id: int, r: Request):
        """Изменить лимит подключений, квоту, срок или заметку."""
        _, error = _admin_api_guard(r)
        if error:
            return error
        body = await r.json()
        sets, params = [], []
        if "max_conns" in body:
            try:
                value = int(body["max_conns"])
            except (TypeError, ValueError):
                return JSONResponse(
                    {"error": "лимит подключений — целое число"}, status_code=400
                )
            if not 1 <= value <= 512:
                return JSONResponse(
                    {"error": "лимит подключений: 1–512"}, status_code=400
                )
            sets.append("max_conns=?")
            params.append(value)
        if "quota_gb" in body:
            try:
                value = int(float(body["quota_gb"]) * GB)
            except (TypeError, ValueError):
                return JSONResponse({"error": "квота — число в ГБ"}, status_code=400)
            if not 0 <= value <= 100_000 * GB:
                return JSONResponse({"error": "квота вне диапазона"}, status_code=400)
            sets.append("quota_bytes=?")
            params.append(value)
        if "expires_days" in body:
            try:
                days = int(body["expires_days"] or 0)
            except (TypeError, ValueError):
                return JSONResponse(
                    {"error": "срок — целое число дней"}, status_code=400
                )
            if not 0 <= days <= 3650:
                return JSONResponse(
                    {"error": "срок действия: 0–3650 дней"}, status_code=400
                )
            sets.append("expires_at=?")
            params.append(
                datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=days)
                if days
                else None
            )
        if "note" in body:
            sets.append("note=?")
            params.append(str(body["note"] or "").strip()[:255])
        if not sets:
            return JSONResponse({"error": "нет изменений"}, status_code=400)
        async with db.connect() as d:
            try:
                async with d.transaction():
                    row = await (
                        await d.execute(
                            "SELECT server_id, status FROM tg_proxies WHERE id=?", (proxy_id,)
                        )
                    ).fetchone()
                    if not row:
                        return JSONResponse({"error": "ключ не найден"}, status_code=404)
                    sets_with_timestamp = [*sets, "updated_at=NOW()"]
                    update_params = [*params, proxy_id]
                    await d.execute(
                        f"UPDATE tg_proxies SET {', '.join(sets_with_timestamp)} WHERE id=?",
                        update_params,
                    )
                    server_id = int(row[0]) if row[0] else None
                    deploy = (
                        await mtproxy.sync_server_in_transaction(d, server_id)
                        if server_id and row[1] == "active" else {"changed": False}
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("[TG-PROXIES] update deploy failed id=%s: %s", proxy_id, exc)
                return JSONResponse(
                    {"error": "узел не подтвердил изменение ключа"}, status_code=502
                )
        return JSONResponse({"ok": True, "message": "обновлено", "deploy": deploy})
