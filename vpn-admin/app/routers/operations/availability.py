from app.routers.shared import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Request,
    StarletteResponse,
    _admin_api_guard,
    db,
    settings,
    templates,
)

from app.external_probe import refresh_probe_interval
from app.external_probe_settings import effective_stale_after, set_probe_interval
from app.routers._shared.admin import is_owner_role


def register(app):
    @app.get("/availability", response_class=HTMLResponse)
    async def availability_page(r: Request):
        """Полноценный мониторинг внешней доступности профилей."""
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)
        sess = db.get_session(r)
        if not sess or not is_owner_role(sess.get("role", "")):
            return StarletteResponse("нужны права администратора", status_code=403)

        return templates.TemplateResponse(
            r,
            "availability.html",
            {
                "request": r,
                "csrf_token": sess.get("csrf", ""),
            },
        )

    @app.get("/api/ops/external-probe/settings")
    async def external_probe_settings(r: Request):
        """Return the persistent cadence used by both monitor and laptop."""
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        interval = await refresh_probe_interval(db)
        return JSONResponse(
            {
                "interval_seconds": interval,
                "stale_after_seconds": effective_stale_after(
                    interval, settings.external_probe_stale_after_seconds
                ),
            }
        )

    @app.post("/api/ops/external-probe/settings")
    async def update_external_probe_settings(r: Request):
        """Persist a bounded cadence; the outbound agent picks it up on /config."""
        _, error = _admin_api_guard(r)
        if error:
            return error
        try:
            body = await r.json()
            interval = await set_probe_interval(db, body.get("interval_seconds"))
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        except (TypeError, AttributeError, RuntimeError):
            return JSONResponse({"error": "нужен JSON с интервалом проверки"}, status_code=400)
        await refresh_probe_interval(db)
        return JSONResponse(
            {
                "ok": True,
                "interval_seconds": interval,
                "stale_after_seconds": effective_stale_after(
                    interval, settings.external_probe_stale_after_seconds
                ),
            }
        )
