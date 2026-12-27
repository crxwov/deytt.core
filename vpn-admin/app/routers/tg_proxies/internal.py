from app.routers.shared import (
    JSONResponse,
    Request,
    settings,
)
import json

from .common import (
    GB,
    _internal_token_ok,
    _json_body,
    awg_quota,
    db,
    logger,
    mtproxy,
)


def register(app):
    @app.post("/api/internal/proxy-plans")
    async def internal_issue_proxy_plan(r: Request):
        """Выдача/продление плана прокси по вызову бота после оплаты.

        Защита — внутренний токен (тот же секрет, что miniapp-мост), а не
        сессия админки. Идемпотентно: повторный зов в активном окне продлевает.
        """
        if not _internal_token_ok(r):
            return JSONResponse(
                {"error": "недопустимый внутренний токен"}, status_code=401
            )
        body = await _json_body(r)
        if body is None:
            return JSONResponse({"error": "некорректный JSON-объект"}, status_code=400)
        try:
            tg_id = int(body.get("tg_id"))
        except (TypeError, ValueError):
            return JSONResponse({"error": "нужен числовой tg_id"}, status_code=400)
        if not 1 <= tg_id < 2**63:
            return JSONResponse({"error": "некорректный tg_id"}, status_code=400)
        unlimited_traffic = body.get("unlimited_traffic") is True
        unlimited_time = body.get("unlimited_time") is True
        days = body.get("days")
        try:
            quota_gb = 0 if unlimited_traffic else int(body.get("quota_gb") or settings.mtproxy_plan_default_gb)
        except (TypeError, ValueError):
            return JSONResponse({"error": "квота — целое число ГБ"}, status_code=400)
        if not unlimited_traffic and not 1 <= quota_gb <= 10_000:
            return JSONResponse({"error": "квота: 1–10000 ГБ"}, status_code=400)
        try:
            months = int(body.get("months") or settings.mtproxy_plan_default_months)
            days = int(days) if days is not None else None
        except (TypeError, ValueError):
            return JSONResponse({"error": "срок должен быть задан в днях или месяцах"}, status_code=400)
        if unlimited_time and days is not None:
            return JSONResponse(
                {"error": "нельзя задать и бессрочный план, и срок в днях"}, status_code=400
            )
        if days is None and not unlimited_time and not 1 <= months <= 36:
            return JSONResponse({"error": "срок: 1–36 месяцев"}, status_code=400)
        if days is not None and not 1 <= days <= 365:
            return JSONResponse({"error": "срок: 1–365 дней"}, status_code=400)
        note = str(body.get("note") or "bot").strip()[:255]
        request_key = str(body.get("idempotency_key") or "").strip()[:255]

        if request_key:
            async with db.connect() as d:
                inserted = await (await d.execute(
                    "INSERT INTO proxy_issue_requests (request_key) VALUES (?) "
                    "ON CONFLICT (request_key) DO NOTHING RETURNING request_key",
                    (request_key,),
                )).fetchone()
                if not inserted:
                    previous = await (await d.execute(
                        "SELECT state, response, error FROM proxy_issue_requests WHERE request_key=?",
                        (request_key,),
                    )).fetchone()
                    if previous and previous[0] == "done" and previous[1]:
                        cached = previous[1]
                        if isinstance(cached, str):
                            cached = json.loads(cached)
                        return JSONResponse(cached)
                    if previous and previous[0] == "pending":
                        return JSONResponse(
                            {"error": "операция уже выполняется; повторите запрос позже"},
                            status_code=409,
                        )
                    await d.execute(
                        "UPDATE proxy_issue_requests SET state='pending', error=NULL, updated_at=NOW() "
                        "WHERE request_key=?",
                        (request_key,),
                    )
                await d.commit()

        async with db.connect() as d:
            user = await (
                await d.execute("SELECT tg_id FROM tg_users WHERE tg_id=?", (tg_id,))
            ).fetchone()
        if not user:
            return JSONResponse(
                {"error": "пользователь не найден в базе бота"}, status_code=404
            )

        try:
            result = await mtproxy.issue_plan(
                db,
                tg_id=tg_id,
                quota_bytes=quota_gb * GB,
                months=months,
                days=days,
                unlimited_traffic=unlimited_traffic,
                unlimited_time=unlimited_time,
                note=note,
            )
        except (ValueError, RuntimeError) as exc:
            if request_key:
                async with db.connect() as d:
                    await d.execute(
                        "UPDATE proxy_issue_requests SET state='failed', error=?, updated_at=NOW() WHERE request_key=?",
                        (str(exc)[:255], request_key),
                    )
                    await d.commit()
            return JSONResponse({"error": str(exc)}, status_code=400)
        except Exception:
            logger.exception("[TG-PROXIES] internal issue failed tg_id=%s", tg_id)
            if request_key:
                async with db.connect() as d:
                    await d.execute(
                        "UPDATE proxy_issue_requests SET state='failed', error=?, updated_at=NOW() WHERE request_key=?",
                        ("не удалось выдать план", request_key),
                    )
                    await d.commit()
            return JSONResponse({"error": "не удалось выдать план"}, status_code=502)
        status = await mtproxy.plan_status(db, tg_id)
        response = {"ok": True, "issued": result, "status": status}
        if request_key:
            async with db.connect() as d:
                await d.execute(
                    "UPDATE proxy_issue_requests SET state='done', response=?, updated_at=NOW() WHERE request_key=?",
                    (json.dumps(response, default=str), request_key),
                )
                await d.commit()
        return JSONResponse(response)

    @app.get("/api/internal/proxy-plans/status")
    async def internal_proxy_plan_status(r: Request):
        """Расход/остаток активной квоты прокси для экрана «Мой трафик»."""
        if not _internal_token_ok(r):
            return JSONResponse(
                {"error": "недопустимый внутренний токен"}, status_code=401
            )
        try:
            tg_id = int(r.query_params.get("tg_id"))
        except (TypeError, ValueError):
            return JSONResponse({"error": "нужен числовой tg_id"}, status_code=400)
        if not 1 <= tg_id < 2**63:
            return JSONResponse({"error": "некорректный tg_id"}, status_code=400)
        status = await mtproxy.plan_status(db, tg_id)
        if not status:
            return JSONResponse(
                {"ok": True, "plan": None, "used_bytes": 0, "quota_bytes": 0}
            )
        return JSONResponse(
            {
                "ok": True,
                "plan": status,
                "used_bytes": status["used_bytes"],
                "quota_bytes": status["quota_bytes"],
                "days_left": status["days_left"],
            }
        )

    @app.post("/api/internal/awg-plans")
    async def internal_issue_awg_plan(r: Request):
        """Выдача/продление месячной квоты AmneziaWG по вызову бота.

        Бот передаёт месячную квоту из оплаченного кода покупки. Если поле
        отсутствует, используется совместимый дефолт 30 ГБ. При первой выдаче
        панель сама создаёт AWG-ключ и возвращает vpn:// конфиг.
        """
        if not _internal_token_ok(r):
            return JSONResponse(
                {"error": "недопустимый внутренний токен"}, status_code=401
            )
        body = await _json_body(r)
        if body is None:
            return JSONResponse({"error": "некорректный JSON-объект"}, status_code=400)
        try:
            tg_id = int(body.get("tg_id"))
        except (TypeError, ValueError):
            return JSONResponse({"error": "нужен числовой tg_id"}, status_code=400)
        if not 1 <= tg_id < 2**63:
            return JSONResponse({"error": "некорректный tg_id"}, status_code=400)
        unlimited_traffic = body.get("unlimited_traffic") is True
        unlimited_time = body.get("unlimited_time") is True
        try:
            months = int(body.get("months") or 1)
        except (TypeError, ValueError):
            return JSONResponse(
                {"error": "срок — целое число месяцев"}, status_code=400
            )
        if not unlimited_time and not 1 <= months <= 36:
            return JSONResponse({"error": "срок: 1–36 месяцев"}, status_code=400)
        try:
            quota_gb = (
                0 if unlimited_traffic
                else int(body.get("quota_gb") or settings.awg_plan_default_gb)
            )
        except (TypeError, ValueError):
            return JSONResponse(
                {"error": "квота — целое число ГБ"}, status_code=400
            )
        if not unlimited_traffic and not 30 <= quota_gb <= 10_000:
            return JSONResponse(
                {"error": "квота AmneziaWG: 30–10000 ГБ в месяц"}, status_code=400
            )
        quota_bytes = 0 if unlimited_traffic else quota_gb * (1 if unlimited_time else months) * GB
        request_key = str(body.get("idempotency_key") or "").strip()[:255]

        if request_key:
            async with db.connect() as d:
                inserted = await (await d.execute(
                    "INSERT INTO awg_issue_requests (request_key) VALUES (?) "
                    "ON CONFLICT (request_key) DO NOTHING RETURNING request_key",
                    (request_key,),
                )).fetchone()
                if not inserted:
                    previous = await (await d.execute(
                        "SELECT state, response FROM awg_issue_requests WHERE request_key=?",
                        (request_key,),
                    )).fetchone()
                    if previous and previous[0] == "done" and previous[1]:
                        cached = previous[1]
                        if isinstance(cached, str):
                            cached = json.loads(cached)
                        return JSONResponse(cached)
                    if previous and previous[0] == "pending":
                        return JSONResponse(
                            {"error": "операция уже выполняется; повторите запрос позже"},
                            status_code=409,
                        )
                    await d.execute(
                        "UPDATE awg_issue_requests SET state='pending', error=NULL, updated_at=NOW() "
                        "WHERE request_key=?",
                        (request_key,),
                    )
                await d.commit()

        async with db.connect() as d:
            user = await (
                await d.execute("SELECT tg_id FROM tg_users WHERE tg_id=?", (tg_id,))
            ).fetchone()
        if not user:
            return JSONResponse(
                {"error": "пользователь не найден в базе бота"}, status_code=404
            )

        try:
            result = await awg_quota.issue_awg_plan(
                db,
                tg_id=tg_id,
                quota_bytes=quota_bytes,
                months=months,
                unlimited_traffic=unlimited_traffic,
                unlimited_time=unlimited_time,
            )
        except (ValueError, RuntimeError) as exc:
            if request_key:
                async with db.connect() as d:
                    await d.execute(
                        "UPDATE awg_issue_requests SET state='failed', error=?, updated_at=NOW() WHERE request_key=?",
                        (str(exc)[:255], request_key),
                    )
                    await d.commit()
            return JSONResponse({"error": str(exc)}, status_code=400)
        except Exception:
            logger.exception("[TG-PROXIES] internal awg issue failed tg_id=%s", tg_id)
            if request_key:
                async with db.connect() as d:
                    await d.execute(
                        "UPDATE awg_issue_requests SET state='failed', error=?, updated_at=NOW() WHERE request_key=?",
                        ("не удалось выдать квоту AmneziaWG", request_key),
                    )
                    await d.commit()
            return JSONResponse(
                {"error": "не удалось выдать квоту AmneziaWG"}, status_code=502
            )
        response = {"ok": True, "plan": result}
        if request_key:
            async with db.connect() as d:
                await d.execute(
                    "UPDATE awg_issue_requests SET state='done', response=?, updated_at=NOW() WHERE request_key=?",
                    (json.dumps(response, default=str), request_key),
                )
                await d.commit()
        return JSONResponse(response)

    @app.post("/api/internal/user-plans/revoke")
    async def internal_revoke_user_plans(r: Request):
        """Отзыв всех активных планов пользователя с подтверждением на узлах."""
        if not _internal_token_ok(r):
            return JSONResponse(
                {"error": "недопустимый внутренний токен"}, status_code=401
            )
        body = await _json_body(r)
        if body is None:
            return JSONResponse({"error": "некорректный JSON-объект"}, status_code=400)
        try:
            tg_id = int(body.get("tg_id"))
        except (TypeError, ValueError):
            return JSONResponse({"error": "нужен числовой tg_id"}, status_code=400)
        if not 1 <= tg_id < 2**63:
            return JSONResponse({"error": "некорректный tg_id"}, status_code=400)
        reason = str(body.get("reason") or "payment-reversal").strip()[:255]

        async with db.connect() as d:
            proxy_rows = await (await d.execute(
                "SELECT id FROM proxy_plans WHERE tg_id=? AND status='active' ORDER BY id",
                (tg_id,),
            )).fetchall()
            awg_rows = await (await d.execute(
                "SELECT id FROM awg_plans WHERE tg_id=? AND status='active' ORDER BY id",
                (tg_id,),
            )).fetchall()

        revoked_proxy: list[int] = []
        revoked_awg: list[int] = []
        try:
            for row in proxy_rows:
                await mtproxy.revoke_plan(db, int(row[0]), reason=reason)
                revoked_proxy.append(int(row[0]))
            for row in awg_rows:
                await awg_quota.revoke_awg_plan(db, int(row[0]), reason=reason)
                revoked_awg.append(int(row[0]))
        except Exception:
            logger.exception("[TG-PROXIES] user plan revoke failed tg_id=%s", tg_id)
            return JSONResponse(
                {"error": "не удалось подтвердить отзыв планов на узлах"}, status_code=502
            )
        return JSONResponse({
            "ok": True,
            "tg_id": tg_id,
            "proxy_plans": revoked_proxy,
            "awg_plans": revoked_awg,
        })

    @app.get("/api/internal/traffic-summary")
    async def internal_traffic_summary(r: Request):
        """Сводка по обеим квотам для экрана «Мой трафик» в боте."""
        if not _internal_token_ok(r):
            return JSONResponse(
                {"error": "недопустимый внутренний токен"}, status_code=401
            )
        try:
            tg_id = int(r.query_params.get("tg_id"))
        except (TypeError, ValueError):
            return JSONResponse({"error": "нужен числовой tg_id"}, status_code=400)
        if not 1 <= tg_id < 2**63:
            return JSONResponse({"error": "некорректный tg_id"}, status_code=400)
        proxy = await mtproxy.plan_status(db, tg_id)
        awg = await awg_quota.awg_plan_status(db, tg_id)
        return JSONResponse({"ok": True, "proxy": proxy, "awg": awg})
