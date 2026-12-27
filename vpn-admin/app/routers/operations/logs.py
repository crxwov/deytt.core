from app.routers.shared import (
    HTMLResponse,
    RedirectResponse,
    Request,
    StarletteResponse,
    _safe_csv_cell,
    db,
    describe_user_action,
    format_log_event,
    templates,
)
from urllib.parse import urlencode


LOG_PAGE_SIZE = 50
LOG_EXPORT_LIMIT = 10_000


def _log_filters(tg_id, action, days):
    conditions = []
    args = []
    if tg_id:
        conditions.append(f"a.tg_id = ${len(args) + 1}")
        args.append(tg_id)
    if action:
        conditions.append(f"a.action_type = ${len(args) + 1}")
        args.append(action)
    from datetime import datetime, timedelta

    conditions.append(f"a.timestamp >= ${len(args) + 1}")
    args.append(datetime.now() - timedelta(days=days))
    conditions.append("NOT (a.action_type = 'callback' AND a.payload LIKE '[callback%')")
    return " WHERE " + " AND ".join(conditions), tuple(args)


def register(app):
    @app.get("/logs", response_class=HTMLResponse)
    async def logs_page(
        r: Request, tg_id: int = None, action: str = None, days: int = 7, page: int = 1
    ):
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)

        # Avoid unbounded scans and keep the PostgreSQL timestamp parameter typed.
        days = max(1, min(days, 90))

        async with db.connect() as d:
            where, args = _log_filters(tg_id, action, days)
            query = (
                "SELECT a.tg_id, COALESCE(u.username, ''), a.action_type, a.payload, a.timestamp "
                "FROM user_actions a LEFT JOIN tg_users u ON u.tg_id = a.tg_id"
            )
            count = await (
                await d.execute(
                    "SELECT COUNT(*) FROM user_actions a" + where, args
                )
            ).fetchone()
            total_count = int(count[0] or 0) if count else 0
            total_pages = max(1, (total_count + LOG_PAGE_SIZE - 1) // LOG_PAGE_SIZE)
            page = min(max(page, 1), total_pages)

            query += (
                where
                + f" ORDER BY a.timestamp DESC, a.id DESC LIMIT ${len(args) + 1}"
                + f" OFFSET ${len(args) + 2}"
            )

            raw_logs = await (
                await d.execute(
                    query, args + (LOG_PAGE_SIZE, (page - 1) * LOG_PAGE_SIZE)
                )
            ).fetchall()
            logs = [
                format_log_event((row[0], row[2], row[3], row[4]), row[1] or "")
                for row in raw_logs
            ]

            # Получаем список уникальных действий для фильтра
            actions = await (
                await d.execute(
                    "SELECT DISTINCT action_type FROM user_actions ORDER BY action_type"
                )
            ).fetchall()
            action_list = [
                {"value": row[0], "label": describe_user_action(row[0])["label"]}
                for row in actions
            ]

            # Статистика по действиям
            from datetime import datetime, timedelta

            cutoff_stats = datetime.now() - timedelta(days=7)
            raw_stats = await (
                await d.execute(
                    "SELECT action_type, COUNT(*) as count FROM user_actions "
                    "WHERE timestamp >= ? AND NOT (action_type = 'callback' AND payload LIKE '[callback%') "
                    "GROUP BY action_type ORDER BY count DESC LIMIT 10",
                    (cutoff_stats,),
                )
            ).fetchall()
            stats = [
                {"label": describe_user_action(row[0])["label"], "count": int(row[1])}
                for row in raw_stats
            ]

        filter_params = {"days": days}
        if tg_id is not None:
            filter_params["tg_id"] = tg_id
        if action:
            filter_params["action"] = action

        return templates.TemplateResponse(
            r,
            "logs.html",
            {
                "request": r,
                "logs": logs,
                "actions": action_list,
                "stats": stats,
                "total_count": total_count,
                "page": page,
                "total_pages": total_pages,
                "previous_page_url": (
                    "/admin/logs?"
                    + urlencode({**filter_params, "page": page - 1})
                    if page > 1
                    else None
                ),
                "next_page_url": (
                    "/admin/logs?"
                    + urlencode({**filter_params, "page": page + 1})
                    if page < total_pages
                    else None
                ),
                "filter_tg_id": tg_id,
                "filter_action": action,
                "filter_days": days,
            },
        )

    @app.get("/logs/export.csv")
    async def export_logs_csv(
        r: Request, tg_id: int = None, action: str = None, days: int = 7
    ):
        if not db.check_auth(r):
            return StarletteResponse(b"unauthorized", status_code=401)

        days = max(1, min(days, 90))
        where, args = _log_filters(tg_id, action, days)
        async with db.connect() as d:
            rows = await (await d.execute(
                "SELECT a.tg_id, COALESCE(u.username, ''), a.action_type, a.payload, a.timestamp "
                "FROM user_actions a LEFT JOIN tg_users u ON u.tg_id = a.tg_id"
                + where
                + f" ORDER BY a.timestamp DESC, a.id DESC LIMIT {LOG_EXPORT_LIMIT + 1}",
                args,
            )).fetchall()

        import csv
        import io

        truncated = len(rows) > LOG_EXPORT_LIMIT
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Telegram ID", "Username", "Тип действия", "Детали", "Время"])
        for row in rows[:LOG_EXPORT_LIMIT]:
            writer.writerow([_safe_csv_cell(value) for value in row])
        if truncated:
            writer.writerow(["Экспорт ограничен 10 000 событиями; уменьшите период или уточните фильтр."])

        return StarletteResponse(
            content="\ufeff" + output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="user_actions.csv"'},
        )
