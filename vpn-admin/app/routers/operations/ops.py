from app.routers.shared import (
    HTMLResponse,
    RedirectResponse,
    Request,
    StarletteResponse,
    db,
    templates,
)
from app.routers._shared.admin import _admin_page_allowed, is_owner_role


def register(app):
    @app.get("/ops", response_class=HTMLResponse)
    async def ops_page(r: Request):
        """Операционный центр с безопасными действиями админки."""
        sess = db.get_session(r)
        if not sess or not _admin_page_allowed(r):
            return RedirectResponse(url="/", status_code=302)
        if sess.get("role") not in {"owner", "admin", "observer"}:
            return StarletteResponse("нужны права администратора", status_code=403)

        async with db.connect() as d:
            total_users = (
                await (await d.execute("SELECT COUNT(*) FROM tg_users")).fetchone()
            )[0]
            blocked_users = (
                await (
                    await d.execute(
                        "SELECT COUNT(*) FROM tg_users WHERE blocked_at IS NOT NULL"
                    )
                ).fetchone()
            )[0]
            active_clients = (
                await (
                    await d.execute("SELECT COUNT(*) FROM clients WHERE is_active=1")
                ).fetchone()
            )[0]
            awg_clients = (
                await (
                    await d.execute(
                        "SELECT COUNT(*) FROM clients WHERE is_active=1 AND type IN ('wireguard', 'wireguard31', 'multi')"
                    )
                ).fetchone()
            )[0]
            hysteria_clients = (
                await (
                    await d.execute(
                        "SELECT COUNT(*) FROM clients WHERE is_active=1 AND type IN ('hysteria', 'multi')"
                    )
                ).fetchone()
            )[0]
            server_count = (
                await (
                    await d.execute("SELECT COUNT(*) FROM servers WHERE is_active=TRUE")
                ).fetchone()
            )[0]

        return templates.TemplateResponse(
            r,
            "ops.html",
            {
                "request": r,
                "can_manage_ops": is_owner_role(sess.get("role", "")),
                "csrf_token": sess.get("csrf", "") if sess else "",
                "total_users": total_users,
                "blocked_users": blocked_users,
                "active_clients": active_clients,
                "awg_clients": awg_clients,
                "hysteria_clients": hysteria_clients,
                "server_count": server_count,
            },
        )
