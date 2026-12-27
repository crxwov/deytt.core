from app.routers.shared import (
    JSONResponse,
    Request,
    _admin_api_guard,
    asyncio,
)
from .common import db, logger, mtproxy


def register(app):
    @app.post("/api/tg-proxies/sync")
    async def sync_tg_proxies(r: Request):
        """Пересобрать конфиги всех включённых узлов из БД (+ снять метрики)."""
        _, error = _admin_api_guard(r)
        if error:
            return error
        body = {}
        try:
            if await r.body():
                body = await r.json()
        except Exception:  # noqa: BLE001 — тело может быть пустым
            body = {}
        server_id = body.get("server_id")
        if server_id:
            if not str(server_id).isdigit():
                return JSONResponse(
                    {"error": "server_id должен быть числом"}, status_code=400
                )
            server_id = int(server_id)
            try:
                results = [await mtproxy.sync_server(db, server_id, force=True)]
            except Exception as exc:  # noqa: BLE001
                results = [{"server_id": server_id, "error": str(exc)}]
        else:
            results = await mtproxy.sync_all(db)
        try:
            await mtproxy.collect_enabled_nodes_stats(db)
        except Exception:  # noqa: BLE001
            logger.warning(
                "[TG-PROXIES] stats refresh after sync failed", exc_info=True
            )
        return JSONResponse({"ok": True, "results": results})

    @app.post("/api/tg-proxies/stats-refresh")
    async def refresh_tg_proxy_stats(r: Request):
        """Снять live-метрики с включённых узлов без переустановки конфигов."""
        _, error = _admin_api_guard(r)
        if error:
            return error
        updated = await mtproxy.collect_enabled_nodes_stats(db)
        return JSONResponse({"ok": True, "updated": updated})

    @app.post("/api/tg-proxies/nodes")
    async def configure_tg_proxy_node(r: Request):
        """Включить узел в раздачу и задать его публичные параметры."""
        sess, error = _admin_api_guard(r)
        if error:
            return error
        body = await r.json()
        server_id = body.get("server_id")
        if not str(server_id or "").isdigit():
            return JSONResponse({"error": "нужен id сервера"}, status_code=400)
        server_id = int(server_id)  # asyncpg: int-колонка не принимает строку
        try:
            port = int(body.get("port") or 443)
        except (TypeError, ValueError):
            return JSONResponse({"error": "порт — целое число"}, status_code=400)
        if not 1 <= port <= 65535:
            return JSONResponse({"error": "порт вне диапазона"}, status_code=400)
        endpoint = str(body.get("endpoint") or "").strip().lower()
        if endpoint and not mtproxy.HOSTNAME_RE.fullmatch(endpoint):
            return JSONResponse(
                {"error": "endpoint: домен или IP без схемы"}, status_code=400
            )
        tls_domain = str(body.get("tls_domain") or "").strip().lower()
        if tls_domain and not mtproxy.HOSTNAME_RE.fullmatch(tls_domain):
            return JSONResponse({"error": "некорректный TLS-домен"}, status_code=400)
        enabled = bool(body.get("enabled", True))
        # 'local' — управление самой control plane через sudo (root-SSH закрыт
        # политикой sshd); задаётся осознанно, из UI не выставляется.
        transport = str(body.get("transport") or "").strip().lower()
        if transport and transport not in ("ssh", "local"):
            return JSONResponse({"error": "transport: ssh или local"}, status_code=400)

        revoked_ids = []
        async with db.connect() as d:
            row = await (
                await d.execute("SELECT id FROM servers WHERE id=?", (server_id,))
            ).fetchone()
            if not row:
                return JSONResponse({"error": "сервер не найден"}, status_code=404)
            if not tls_domain and enabled:
                # ee-ссылки содержат домен: без TLS-домена на узле они ломается
                stale = await (
                    await d.execute(
                        "SELECT COUNT(*) FROM tg_proxies WHERE server_id=? AND status='active' AND mode='tls'",
                        (int(server_id),),
                    )
                ).fetchone()
                if int(stale[0]) > 0:
                    return JSONResponse(
                        {
                            "error": f"на узле {stale[0]} активных tls-ключей — сначала отзовите их или задайте домен"
                        },
                        status_code=409,
                    )
            await d.execute(
                "UPDATE servers SET mtproxy_enabled=?, mtproxy_endpoint=?, mtproxy_port=?, "
                "mtproxy_tls_domain=?, mtproxy_config_hash='', "
                "mtproxy_transport=COALESCE(NULLIF(?, ''), mtproxy_transport), "
                "updated_at=NOW() WHERE id=?",
                (enabled, endpoint, port, tls_domain, transport, int(server_id)),
            )
            if not enabled:
                revoked_rows = await (
                    await d.execute(
                        "SELECT id FROM tg_proxies WHERE server_id=? AND status='active'",
                        (int(server_id),),
                    )
                ).fetchall()
                revoked_ids = [int(item[0]) for item in revoked_rows]
                await d.execute(
                    "UPDATE tg_proxies SET status='revoked', revoked_at=NOW() "
                    "WHERE server_id=? AND status='active'",
                    (int(server_id),),
                )
            await d.commit()
        logger.warning(
            "[TG-PROXIES] node server_id=%s enabled=%s by admin_id=%s",
            server_id,
            enabled,
            sess.get("user_id", "unknown"),
        )
        deploy = None
        if not enabled:
            try:
                deploy = await mtproxy.sync_server(
                    db, int(server_id), force=True, allow_disabled=True
                )
            except Exception as exc:  # noqa: BLE001
                async with db.connect() as d:
                    for proxy_id in revoked_ids:
                        await d.execute(
                            "UPDATE tg_proxies SET status='active', revoked_at=NULL, updated_at=NOW() "
                            "WHERE id=? AND status='revoked'", (proxy_id,)
                        )
                    await d.commit()
                return JSONResponse(
                    {"error": "узел не подтверждает отзыв ключей", "detail": str(exc)},
                    status_code=502,
                )
        else:
            try:
                deploy = await mtproxy.sync_server(db, int(server_id), force=True)
            except Exception as exc:  # noqa: BLE001
                return JSONResponse(
                    {"error": "узел не применил конфигурацию", "detail": str(exc)},
                    status_code=502,
                )
        return JSONResponse({"ok": True, "message": "узел сохранён", "deploy": deploy})

    @app.post("/api/tg-proxies/nodes/{server_id}/bootstrap")
    async def bootstrap_tg_proxy_node(server_id: int, r: Request):
        """Установить движок и systemd-юнит на узле (идемпотентно)."""
        sess, error = _admin_api_guard(r)
        if error:
            return error
        async with db.connect() as d:
            servers = await mtproxy.list_enabled_servers(db)
            server = next((s for s in servers if s["id"] == server_id), None)
            if not server:
                return JSONResponse(
                    {"error": "узел не включён для Telegram-прокси"}, status_code=400
                )
        try:
            result = await mtproxy.bootstrap_node(server)
        except (RuntimeError, asyncio.TimeoutError) as exc:
            return JSONResponse(
                {"error": str(exc) or "узел не ответил"}, status_code=502
            )
        except Exception:
            logger.exception("[TG-PROXIES] bootstrap failed server_id=%s", server_id)
            return JSONResponse(
                {"error": "не удалось установить движок на узел"}, status_code=502
            )
        try:
            deploy = await mtproxy.sync_server(db, server_id, force=True)
        except Exception as exc:  # noqa: BLE001
            deploy = {"changed": False, "error": str(exc)}
        async with db.connect() as d:
            await d.execute(
                "UPDATE servers SET mtproxy_installed_at=NOW(), updated_at=NOW() WHERE id=?",
                (server_id,),
            )
            await d.commit()
        logger.warning(
            "[TG-PROXIES] node bootstrapped server_id=%s by admin_id=%s",
            server_id,
            sess.get("user_id", "unknown"),
        )
        return JSONResponse({"ok": True, "result": result, "deploy": deploy})
