from app.routers.shared import (
    HTMLResponse,
    RedirectResponse,
    Request,
    StarletteResponse,
    _safe_csv_cell,
    _serialize_daily_counts,
    db,
    logger,
    templates,
    usage_tracker,
)
from urllib.parse import urlencode



RENEWAL_PAGE_SIZE = 50
RENEWAL_EXPORT_LIMIT = 10_000


def _renewal_filters(days, query):
    conditions = [
        "u.blocked_at IS NULL",
        "u.access_type IN ('trial', 'premium')",
        "u.subscription_expires_at > CURRENT_TIMESTAMP",
        "u.subscription_expires_at <= CURRENT_TIMESTAMP + ($1::integer * INTERVAL '1 day')",
    ]
    args = [days]
    if query:
        search_param = len(args) + 1
        conditions.append(
            f"(CAST(u.tg_id AS TEXT) LIKE ${search_param} "
            f"OR COALESCE(u.username, '') ILIKE ${search_param} "
            f"OR COALESCE(u.first_name, '') ILIKE ${search_param})"
        )
        args.append(f"%{query}%")
    return " WHERE " + " AND ".join(conditions), tuple(args)


def register(app):
    @app.get("/dashboard", response_class=HTMLResponse)
    async def dashboard(r: Request):
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)

        async with db.connect() as d:
            # Общая статистика
            total_users = (
                await (await d.execute("SELECT COUNT(*) FROM tg_users")).fetchone()
            )[0]
            total_clients = (
                await (
                    await d.execute("SELECT COUNT(*) FROM clients WHERE is_active=1")
                ).fetchone()
            )[0]
            total_servers = (
                await (await d.execute("SELECT COUNT(*) FROM servers WHERE is_active=TRUE")).fetchone()
            )[0]
            renewal_where, renewal_args = _renewal_filters(7, "")
            expiring_subscriptions = (
                await (
                    await d.execute(
                        "SELECT COUNT(*) FROM tg_users u" + renewal_where,
                        renewal_args,
                    )
                ).fetchone()
            )[0]

            # Регистрация по дням (последние 30 дней)
            reg_by_day = await (
                await d.execute("""
                SELECT DATE(registered_at) as day, COUNT(*) as count
                FROM tg_users
                WHERE registered_at IS NOT NULL
                GROUP BY DATE(registered_at)
                ORDER BY day DESC
                LIMIT 30
            """)
            ).fetchall()
            reg_by_day = _serialize_daily_counts(reg_by_day)

            # Payments are persisted in `payments`; user_actions contains only
            # an operator/audit event and is not a settlement ledger.
            payments_by_day = await (
                await d.execute("""
                SELECT DATE(created_at) as day, COUNT(*) as count
                FROM payments
                WHERE reversed_at IS NULL
                GROUP BY DATE(created_at)
                ORDER BY day DESC
                LIMIT 30
            """)
            ).fetchall()
            payments_by_day = _serialize_daily_counts(payments_by_day)
            payment_totals = await (
                await d.execute("""
                SELECT COUNT(*) FILTER (WHERE reversed_at IS NULL),
                       COUNT(*) FILTER (WHERE reversed_at IS NULL AND telegram_charge_id LIKE 'platega:%'),
                       COUNT(*) FILTER (WHERE reversed_at IS NULL AND telegram_charge_id NOT LIKE 'platega:%')
                FROM payments
            """)
            ).fetchone()

            try:
                usage_by_id, usage_available, usage_sampled_at = (
                    await usage_tracker.current_snapshot()
                )
            except Exception as exc:
                usage_available = False
                usage_sampled_at = None
                logger.warning("[DASHBOARD] Live usage snapshot failed: %s", exc)
                try:
                    usage_by_id = await usage_tracker.totals()
                except Exception as totals_exc:
                    logger.error("[DASHBOARD] Stored usage unavailable: %s", totals_exc)
                    usage_by_id = {}

            client_rows = await (
                await d.execute("""
                SELECT c.id, c.name, c.type, c.client_pubkey, COALESCE(u.username, '')
                FROM clients c
                LEFT JOIN tg_users u ON u.tg_id = c.tg_id
                WHERE c.is_active = 1
            """)
            ).fetchall()
            top_clients = []
            for client_id, name, client_type, pubkey, username in client_rows:
                stats = usage_by_id.get(client_id, {})
                if not usage_available or not stats.get("online"):
                    continue
                top_clients.append(
                    {
                        "pubkey": (pubkey or client_type or "—")[:16],
                        "username": username or name,
                        "rx": stats.get("rx", "0 B"),
                        "tx": stats.get("tx", "0 B"),
                        "total": int(stats.get("rx_bytes", 0) or 0)
                        + int(stats.get("tx_bytes", 0) or 0),
                        "last_handshake": stats.get("last_handshake", "active"),
                    }
                )

            top_clients.sort(key=lambda x: x["total"], reverse=True)
            top_clients = top_clients[:10]

        return templates.TemplateResponse(
            r,
            "dashboard.html",
            {
                "request": r,
                "total_users": total_users,
                "total_servers": total_servers,
                "payments_total": int(payment_totals[0] or 0),
                "platega_payments": int(payment_totals[1] or 0),
                "stars_payments": int(payment_totals[2] or 0),
                "expiring_subscriptions": int(expiring_subscriptions or 0),
                "total_clients": total_clients,
                "reg_by_day": reg_by_day,
                "payments_by_day": payments_by_day,
                "top_clients": top_clients,
                "usage_available": usage_available,
                "usage_sampled_at": usage_sampled_at.isoformat() if usage_sampled_at else None,
            },
        )

    @app.get("/renewals", response_class=HTMLResponse)
    async def renewals_page(r: Request, days: int = 7, q: str = "", page: int = 1):
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)

        days = days if days in (7, 14, 30) else 7
        query = q.strip()[:100]
        query = query[1:] if query.startswith("@") else query
        page = max(1, page)
        where, args = _renewal_filters(days, query)

        async with db.connect() as d:
            count_row = await (
                await d.execute("SELECT COUNT(*) FROM tg_users u" + where, args)
            ).fetchone()
            total_count = int(count_row[0] or 0) if count_row else 0
            total_pages = max(
                1, (total_count + RENEWAL_PAGE_SIZE - 1) // RENEWAL_PAGE_SIZE
            )
            page = min(page, total_pages)
            limit_index = len(args) + 1
            raw_rows = await (
                await d.execute(
                    "SELECT u.tg_id, COALESCE(u.username, ''), COALESCE(u.first_name, ''), "
                    "u.access_type, u.subscription_expires_at FROM tg_users u"
                    + where
                    + f" ORDER BY u.subscription_expires_at ASC, u.tg_id ASC "
                    + f"LIMIT ${limit_index} OFFSET ${limit_index + 1}",
                    args + (RENEWAL_PAGE_SIZE, (page - 1) * RENEWAL_PAGE_SIZE),
                )
            ).fetchall()

        renewals = [
            {
                "tg_id": row[0],
                "username": row[1] or "",
                "first_name": row[2] or "",
                "access_type": row[3],
                "expires_at": row[4].strftime("%d.%m.%Y %H:%M") if row[4] else "—",
                "expires_iso": row[4].isoformat() if row[4] else "",
            }
            for row in raw_rows
        ]
        filters = {"days": days}
        if query:
            filters["q"] = query
        export_url = "/admin/renewals/export.csv?" + urlencode(filters)
        return templates.TemplateResponse(
            r,
            "renewals.html",
            {
                "request": r,
                "renewals": renewals,
                "days": days,
                "search_query": query,
                "total_count": total_count,
                "page": page,
                "total_pages": total_pages,
                "export_url": export_url,
                "previous_page_url": (
                    "/admin/renewals?" + urlencode({**filters, "page": page - 1})
                    if page > 1
                    else None
                ),
                "next_page_url": (
                    "/admin/renewals?" + urlencode({**filters, "page": page + 1})
                    if page < total_pages
                    else None
                ),
            },
        )

    @app.get("/renewals/export.csv")
    async def renewals_csv(r: Request, days: int = 7, q: str = ""):
        if not db.check_auth(r):
            return StarletteResponse(b"unauthorized", status_code=401)

        days = days if days in (7, 14, 30) else 7
        query = q.strip()[:100]
        query = query[1:] if query.startswith("@") else query
        where, args = _renewal_filters(days, query)
        async with db.connect() as d:
            rows = await (
                await d.execute(
                    "SELECT u.tg_id, COALESCE(u.username, ''), COALESCE(u.first_name, ''), "
                    "u.access_type, u.subscription_expires_at FROM tg_users u"
                    + where
                    + f" ORDER BY u.subscription_expires_at ASC, u.tg_id ASC LIMIT {RENEWAL_EXPORT_LIMIT + 1}",
                    args,
                )
            ).fetchall()

        import csv
        import io

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Telegram ID", "Username", "Имя", "Тип доступа", "Истекает"])
        for tg_id, username, first_name, access_type, expires_at in rows[
            :RENEWAL_EXPORT_LIMIT
        ]:
            writer.writerow([_safe_csv_cell(value) for value in (
                tg_id,
                username,
                first_name,
                "премиум" if access_type == "premium" else "пробный",
                expires_at,
            )])
        if len(rows) > RENEWAL_EXPORT_LIMIT:
            writer.writerow(["Экспорт ограничен 10 000 записей; уточните поиск."])
        return StarletteResponse(
            content="\ufeff" + output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="subscription_renewals.csv"'
            },
        )

    @app.get("/api/dashboard/stats")
    async def dashboard_stats(r: Request):
        if not db.check_auth(r):
            return StarletteResponse(b"unauthorized", status_code=401)

        async with db.connect() as d:
            # Регистрация по дням
            reg_by_day = await (
                await d.execute("""
                SELECT DATE(registered_at) as day, COUNT(*) as count
                FROM tg_users
                WHERE registered_at IS NOT NULL
                GROUP BY DATE(registered_at)
                ORDER BY day DESC
                LIMIT 30
            """)
            ).fetchall()

            # Same settlement ledger as the page render path.
            payments_by_day = await (
                await d.execute("""
                SELECT DATE(created_at) as day, COUNT(*) as count
                FROM payments
                WHERE reversed_at IS NULL
                GROUP BY DATE(created_at)
                ORDER BY day DESC
                LIMIT 30
            """)
            ).fetchall()

            try:
                usage_by_id, usage_available, usage_sampled_at = (
                    await usage_tracker.current_snapshot()
                )
            except Exception as exc:
                usage_available = False
                usage_sampled_at = None
                logger.warning("[DASHBOARD] Stats snapshot failed: %s", exc)
                try:
                    usage_by_id = await usage_tracker.totals()
                except Exception:
                    usage_by_id = {}
            active_now = sum(1 for stats in usage_by_id.values() if stats.get("online"))
            total_peers = (
                await (
                    await d.execute("SELECT COUNT(*) FROM clients WHERE is_active=1")
                ).fetchone()
            )[0]
            total_servers = (
                await (await d.execute("SELECT COUNT(*) FROM servers WHERE is_active=TRUE")).fetchone()
            )[0]
            payment_totals = await (
                await d.execute("""
                SELECT COUNT(*) FILTER (WHERE reversed_at IS NULL),
                       COUNT(*) FILTER (WHERE reversed_at IS NULL AND telegram_charge_id LIKE 'platega:%'),
                       COUNT(*) FILTER (WHERE reversed_at IS NULL AND telegram_charge_id NOT LIKE 'platega:%')
                FROM payments
            """)
            ).fetchone()

            return {
                "registrations": [
                    {"day": day, "count": count}
                    for day, count in _serialize_daily_counts(reg_by_day)
                ],
                "payments": [
                    {"day": day, "count": count}
                    for day, count in _serialize_daily_counts(payments_by_day)
                ],
                "active_now": active_now if usage_available else None,
                "usage_available": usage_available,
                "usage_sampled_at": usage_sampled_at.isoformat() if usage_sampled_at else None,
                "total_peers": total_peers,
                "total_servers": total_servers,
                "payments_total": int(payment_totals[0] or 0),
                "platega_payments": int(payment_totals[1] or 0),
                "stars_payments": int(payment_totals[2] or 0),
            }
