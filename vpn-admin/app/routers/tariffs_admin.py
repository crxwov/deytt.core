"""Owner-only editor for the shared tariff price grid."""

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from app.database import db
from app.logging_config import get_logger
from app.routers._shared.admin import (
    _admin_api_guard,
    _admin_page_allowed,
    is_owner_role,
)
from app.routers.shared import templates
from app.tariff_prices import load_catalog, save_catalog

logger = get_logger("admin-tariffs")


class TariffCatalogBody(BaseModel):
    revision: int = Field(ge=1)
    prices: dict


def register(app):
    @app.get("/tariffs", response_class=HTMLResponse)
    async def tariffs_page(r: Request):
        session = db.get_session(r) or {}
        if not _admin_page_allowed(r) or not is_owner_role(session.get("role", "")):
            return HTMLResponse("недостаточно прав", status_code=403)
        return templates.TemplateResponse(
            r,
            "tariff_catalog.html",
            {"request": r, "csrf_token": session.get("csrf", "")},
        )

    @app.get("/api/tariffs")
    async def get_tariff_prices(r: Request):
        session, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        if not is_owner_role(session.get("role", "")):
            return JSONResponse({"error": "недостаточно прав"}, status_code=403)
        try:
            catalog = await load_catalog()
        except Exception as exc:
            logger.error("[TARIFFS] Catalog read failed: %s", type(exc).__name__)
            return JSONResponse({"error": "не удалось загрузить каталог тарифов"}, status_code=503)
        if catalog is None:
            return JSONResponse({"error": "каталог тарифов недоступен"}, status_code=503)
        return catalog

    @app.post("/api/tariffs")
    async def update_tariff_prices(body: TariffCatalogBody, r: Request):
        session, error = _admin_api_guard(r)
        if error:
            return error
        if not is_owner_role(session.get("role", "")):
            return JSONResponse({"error": "недостаточно прав"}, status_code=403)
        try:
            revision = await save_catalog(body.prices, body.revision)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            logger.error("[TARIFFS] Catalog write failed: %s", type(exc).__name__)
            return JSONResponse({"error": "не удалось сохранить каталог тарифов"}, status_code=503)
        if revision is None:
            return JSONResponse(
                {"error": "каталог изменён в другой сессии; обновите данные"}, status_code=409
            )
        return {"revision": revision}
