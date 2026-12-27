from app.routers.shared import (
    HTMLResponse,
    RedirectResponse,
    Request,
    StarletteResponse,
    settings,
    templates,
)
from .common import (
    PROXY_SELECT,
    _decorate_proxy,
    _proxy_row_to_dict,
    db,
    mtproxy,
)
from app.usage_tracker import format_bytes
from app.routers._shared.admin import is_owner_role


def register(app):
    @app.get("/tg-proxies", response_class=HTMLResponse)
    async def tg_proxies_page(r: Request):
        """Реестр Telegram-прокси: выдача, отзыв, синхронизация узлов."""
        sess = db.get_session(r)
        if not sess:
            return RedirectResponse(url="/", status_code=302)
        if not is_owner_role(sess.get("role", "")):
            return StarletteResponse("нужны права администратора", status_code=403)

        async with db.connect() as d:
            rows = await (
                await d.execute(
                    PROXY_SELECT
                    + "ORDER BY (p.status='active') DESC, p.created_at DESC LIMIT 500"
                )
            ).fetchall()
            proxies = []
            for row in rows:
                link = mtproxy.build_proxy_link(row[5], row[6], row[7], row[8], row[9])
                tme = mtproxy.build_proxy_link(
                    row[5], row[6], row[7], row[8], row[9], tme=True
                )
                proxies.append(_decorate_proxy(_proxy_row_to_dict(row, link, tme)))

            node_rows = await (
                await d.execute(
                    "SELECT s.id, COALESCE(s.name, s.region, s.host), COALESCE(s.host, ''), "
                    "COALESCE(s.domain, ''), "
                    "COALESCE(s.mtproxy_endpoint, ''), COALESCE(s.mtproxy_port, 443), "
                    "COALESCE(s.mtproxy_tls_domain, ''), s.mtproxy_installed_at, "
                    "COALESCE(s.mtproxy_config_hash, ''), COALESCE(s.mtproxy_enabled, FALSE), "
                    "(SELECT COUNT(*) FROM tg_proxies p WHERE p.server_id = s.id AND p.status='active') "
                    "FROM servers s ORDER BY s.created_at"
                )
            ).fetchall()
            nodes = [
                {
                    "id": row[0],
                    "name": row[1],
                    "host": row[2],
                    "domain": row[3],
                    "endpoint": row[4],
                    "port": int(row[5]),
                    "tls_domain": row[6],
                    "installed_at": row[7],
                    "config_hash": row[8],
                    "enabled": bool(row[9]),
                    "key_count": int(row[10]),
                    "endpoint_placeholder": row[3] or row[2],
                }
                for row in node_rows
            ]

            user_rows = await (
                await d.execute(
                    "SELECT tg_id, COALESCE(username, ''), COALESCE(first_name, '') "
                    "FROM tg_users ORDER BY COALESCE(last_activity, registered_at) DESC NULLS LAST LIMIT 300"
                )
            ).fetchall()
            users = [
                {"tg_id": u[0], "username": u[1], "first_name": u[2]} for u in user_rows
            ]

        created_id = None
        try:
            created_id = int(r.query_params.get("created") or "") or None
        except ValueError:
            created_id = None

        return templates.TemplateResponse(
            r,
            "tg_proxies.html",
            {
                "request": r,
                "proxies": proxies,
                "nodes": nodes,
                "users": users,
                "csrf_token": sess.get("csrf", ""),
                "default_max_conns": settings.mtproxy_default_max_conns,
                "default_tls_domain": settings.mtproxy_default_tls_domain,
                "total_traffic_fmt": format_bytes(
                    sum(p["total_octets"] for p in proxies)
                ),
                "created_id": created_id,
            },
            headers={"Cache-Control": "no-store"},
        )
