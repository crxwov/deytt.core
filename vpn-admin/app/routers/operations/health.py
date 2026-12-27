from app.routers.shared import (
    JSONResponse,
    Request,
    _admin_api_guard,
    asyncio,
    db,
    logger,
    protocols,
    time,
)
from app.external_probe import (
    ProbePayloadError,
    overall_probe_state,
    probe_history_summary,
    probe_store,
    target_catalog,
)

from .. import operations as operation_routes


def register(app):
    @app.get("/api/ops/external-probe")
    async def external_probe_health(r: Request):
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        try:
            rows = probe_store.snapshot(target_catalog())
        except ProbePayloadError:
            return JSONResponse({"error": "внешний пробник ещё не настроен"}, status_code=503)
        history_available = True
        try:
            history = await probe_history_summary(db)
        except Exception as exc:  # noqa: BLE001 - live status remains available without history
            history_available = False
            logger.warning(
                "[OPS PROBE] history query failed: %s", type(exc).__name__
            )
            history = {}
        for row in rows:
            row.update(history.get(row["id"], {
                "history_samples_3h": 0,
                "history_failures_3h": 0,
                "history_warnings_3h": 0,
                "latency_p50_3h_ms": None,
                "latency_p95_3h_ms": None,
                "latency_jitter_3h_ms": None,
            }))
        return JSONResponse({
            "status": overall_probe_state(rows),
            "targets": rows,
            "history_available": history_available,
            "history_window": "3h",
            "history_retention_days": 7,
        })

    @app.post("/api/ops/xray-sync")
    async def ops_xray_sync(r: Request):
        """Безопасный ручной запуск существующей фоновой синхронизации Xray."""
        _, error = _admin_api_guard(r)
        if error:
            return error
        if not operation_routes.trigger_xray_sync():
            return JSONResponse(
                {"error": "модуль синхронизации недоступен"}, status_code=503
            )
        logger.info("[OPS] Xray sync triggered from admin panel")
        return JSONResponse({"message": "синхронизация запущена"})

    @app.get("/api/ops/health")
    async def ops_health(r: Request):
        """Проверяет основные зависимости без изменения состояния сервера."""
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error

        started = time.monotonic()
        checks = []

        try:
            async with db.connect() as d:
                row = await (await d.execute("SELECT 1")).fetchone()
            checks.append(
                {
                    "id": "database",
                    "label": "база данных",
                    "status": "ok" if row else "error",
                    "detail": "соединение установлено" if row else "нет ответа",
                }
            )
        except Exception as exc:
            logger.error("[OPS HEALTH] Database probe failed: %s", exc)
            checks.append(
                {
                    "id": "database",
                    "label": "база данных",
                    "status": "error",
                    "detail": "нет соединения",
                }
            )

        try:
            async with db.connect() as d:
                profiles = await protocols.get_profiles(d, force_refresh=True)
            checks.append(
                {
                    "id": "profiles",
                    "label": "профили обхода",
                    "status": "ok" if profiles else "warning",
                    "detail": f"активно: {len(profiles)}",
                }
            )
        except Exception as exc:
            logger.warning("[OPS HEALTH] Profiles probe failed: %s", exc)
            checks.append(
                {
                    "id": "profiles",
                    "label": "профили обхода",
                    "status": "warning",
                    "detail": "проверка недоступна",
                }
            )

        async def probe(label, probe_id, call):
            try:
                result = await asyncio.wait_for(call(), timeout=5)
                return {
                    "id": probe_id,
                    "label": label,
                    "status": "ok",
                    "detail": f"источников: {len(result)}",
                }
            except asyncio.TimeoutError:
                return {
                    "id": probe_id,
                    "label": label,
                    "status": "warning",
                    "detail": "ответ дольше 5 секунд",
                }
            except Exception as exc:
                logger.warning("[OPS HEALTH] %s probe failed: %s", probe_id, exc)
                return {
                    "id": probe_id,
                    "label": label,
                    "status": "warning",
                    "detail": "проверка недоступна",
                }

        checks.extend(
            await asyncio.gather(
                probe("amneziawg", "awg", protocols.get_live_stats),
                probe("hysteria 2", "hysteria", protocols.get_hysteria_stats),
            )
        )
        overall = (
            "error"
            if any(item["status"] == "error" for item in checks)
            else (
                "warning"
                if any(item["status"] == "warning" for item in checks)
                else "ok"
            )
        )
        return JSONResponse(
            {
                "status": overall,
                "checks": checks,
                "latency_ms": round((time.monotonic() - started) * 1000),
            }
        )
