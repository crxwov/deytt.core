"""Pinterest campaign workspace: assets, bulk CSV generation, and attribution."""

import json
import secrets
from datetime import datetime
from pathlib import Path

from fastapi import File, UploadFile
from fastapi.responses import FileResponse, Response

from app.marketing import (
    MAX_ROWS,
    build_csv,
    generated_copy,
    media_url,
    slugify,
    stored_filename,
    tracked_url,
    validate_destination,
    validate_upload,
)

from .shared import (
    HTMLResponse,
    JSONResponse,
    Path,
    RedirectResponse,
    Request,
    _admin_api_guard,
    check_rate_limit,
    datetime,
    db,
    get_client_ip,
    json,
    logger,
    secrets,
    settings,
    templates,
)


def register_admin(app):
    @app.get("/marketing", response_class=HTMLResponse)
    async def marketing_page(r: Request):
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)
        session = db.get_session(r) or {}
        async with db.connect() as d:
            campaigns = await (await d.execute(
                "SELECT c.id, c.slug, c.name, c.board, c.destination_url, c.created_at, "
                "COUNT(DISTINCT a.id), COUNT(DISTINCT k.id) "
                "FROM marketing_campaigns c "
                "LEFT JOIN marketing_assets a ON a.campaign_id=c.id "
                "LEFT JOIN marketing_clicks k ON k.campaign_id=c.id AND k.event_type='telegram_click' "
                "GROUP BY c.id ORDER BY c.created_at DESC, c.id DESC"
            )).fetchall()
        return templates.TemplateResponse(r, "marketing.html", {
            "request": r,
            "active_page": "marketing",
            "csrf_token": session.get("csrf", ""),
            "campaigns": [{
                "id": row[0], "slug": row[1], "name": row[2], "board": row[3],
                "destination_url": row[4], "created_at": row[5],
                "asset_count": int(row[6] or 0), "click_count": int(row[7] or 0),
            } for row in campaigns],
            "max_rows": MAX_ROWS,
            "max_upload_mb": settings.marketing_max_upload_mb,
        })

    @app.post("/api/marketing/campaigns")
    async def create_campaign(r: Request):
        _, error = _admin_api_guard(r)
        if error:
            return error
        try:
            body = await r.json()
            name = str(body.get("name", "")).strip()[:160]
            board = str(body.get("board", "")).strip()[:160]
            destination = validate_destination(body.get("destination_url"))
            if not name:
                name = f"deyttbot pins {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            if not board:
                raise ValueError("укажите доску Pinterest")
            slug = slugify(name)
            async with db.connect() as d:
                existing = await (await d.execute(
                    "SELECT id FROM marketing_campaigns WHERE slug=?", (slug,)
                )).fetchone()
                if existing:
                    slug = f"{slug}-{existing[0]}"
                row = await (await d.execute(
                    "INSERT INTO marketing_campaigns (slug, name, board, destination_url) "
                    "VALUES (?, ?, ?, ?) RETURNING id, slug",
                    (slug, name, board, destination),
                )).fetchone()
                await d.commit()
            return JSONResponse({"ok": True, "id": int(row[0]), "slug": row[1]})
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        except Exception:
            logger.exception("[MARKETING] campaign creation failed")
            return JSONResponse({"error": "не удалось создать кампанию"}, status_code=409)

    @app.post("/api/marketing/campaigns/{campaign_id}/images")
    async def upload_campaign_images(campaign_id: int, r: Request, files: list[UploadFile] = File(...)):
        _, error = _admin_api_guard(r)
        if error:
            return error
        if not files or len(files) > MAX_ROWS:
            return JSONResponse({"error": f"можно загрузить от 1 до {MAX_ROWS} изображений"}, status_code=400)
        root = settings.marketing_storage_dir / str(campaign_id)
        root.mkdir(parents=True, exist_ok=True)
        saved = []
        try:
            async with db.connect() as d:
                campaign = await (await d.execute(
                    "SELECT slug FROM marketing_campaigns WHERE id=?", (campaign_id,)
                )).fetchone()
                if not campaign:
                    return JSONResponse({"error": "кампания не найдена"}, status_code=404)
                max_bytes = int(settings.marketing_max_upload_mb) * 1024 * 1024
                for index, upload in enumerate(files):
                    data = await upload.read(max_bytes + 1)
                    extension = validate_upload(upload.filename or "", upload.content_type or "", len(data), head=data[:16])
                    stored = stored_filename(extension)
                    path = root / stored
                    path.write_bytes(data)
                    asset_slug = f"pin-{secrets.token_hex(4)}-{slugify(Path(upload.filename or '').stem, 'image')[:40]}"
                    await d.execute(
                        "INSERT INTO marketing_assets (campaign_id, slug, original_name, stored_name, media_type) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (campaign_id, asset_slug, (upload.filename or "image")[:255], stored, upload.content_type),
                    )
                    saved.append({"name": upload.filename, "url": media_url(campaign[0], stored)})
                total = int((await (await d.execute(
                    "SELECT COUNT(*) FROM marketing_assets WHERE campaign_id=?", (campaign_id,)
                )).fetchone())[0])
                await d.commit()
            return JSONResponse({"ok": True, "uploaded": saved, "total": total})
        except ValueError as exc:
            for item in saved:
                (root / Path(item["url"]).name).unlink(missing_ok=True)
            return JSONResponse({"error": str(exc)}, status_code=400)
        except Exception:
            logger.exception("[MARKETING] image upload failed campaign_id=%s", campaign_id)
            return JSONResponse({"error": "не удалось сохранить изображения"}, status_code=500)

    @app.post("/api/marketing/campaigns/{campaign_id}/generate")
    async def generate_campaign_csv(campaign_id: int, r: Request):
        _, error = _admin_api_guard(r)
        if error:
            return error
        try:
            body = await r.json()
            count = max(1, min(int(body.get("count", 1)), MAX_ROWS))
            prefix = str(body.get("prefix", "")).strip()[:50]
        except (TypeError, ValueError, json.JSONDecodeError):
            return JSONResponse({"error": "количество строк должно быть числом от 1 до 200"}, status_code=400)
        async with db.connect() as d:
            campaign = await (await d.execute(
                "SELECT slug, board FROM marketing_campaigns WHERE id=?", (campaign_id,)
            )).fetchone()
            assets = await (await d.execute(
                "SELECT id, slug, stored_name FROM marketing_assets WHERE campaign_id=? ORDER BY id LIMIT ?",
                (campaign_id, count),
            )).fetchall()
        if not campaign:
            return JSONResponse({"error": "кампания не найдена"}, status_code=404)
        if len(assets) < count:
            return JSONResponse({"error": f"загружено только {len(assets)} из {count} изображений"}, status_code=400)
        rows = []
        for index, (asset_id, asset_slug, stored) in enumerate(assets):
            title, description, keywords = generated_copy(index, prefix)
            rows.append({
                "Title": title,
                "Media URL": media_url(campaign[0], stored),
                "Pinterest board": campaign[1],
                "Description": description,
                "Link": tracked_url(campaign[0], asset_slug),
                "Publish date": "",
                "Keywords": keywords,
            })
        return Response(
            content=build_csv(rows),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{campaign[0]}-pinterest.csv"'},
        )

def register_public(app):
    @app.api_route("/marketing/media/{campaign_slug}/{stored_name}", methods=["GET", "HEAD"])
    async def marketing_media(campaign_slug: str, stored_name: str):
        if Path(stored_name).name != stored_name or Path(campaign_slug).name != campaign_slug:
            return JSONResponse({"error": "файл не найден"}, status_code=404)
        async with db.connect() as d:
            row = await (await d.execute(
                "SELECT c.id, a.stored_name, a.media_type FROM marketing_assets a "
                "JOIN marketing_campaigns c ON c.id=a.campaign_id "
                "WHERE c.slug=? AND a.stored_name=?", (campaign_slug, stored_name)
            )).fetchone()
        if not row:
            return JSONResponse({"error": "файл не найден"}, status_code=404)
        path = (settings.marketing_storage_dir / str(row[0]) / row[1]).resolve()
        if path.parent.parent != settings.marketing_storage_dir.resolve() or not path.is_file():
            return JSONResponse({"error": "файл не найден"}, status_code=404)
        return FileResponse(path, media_type=row[2], headers={"Cache-Control": "public, max-age=86400"})

    async def _marketing_destination(campaign_slug: str, asset_slug: str, r: Request):
        async with db.connect() as d:
            row = await (await d.execute(
                "SELECT c.id, c.destination_url, a.id FROM marketing_campaigns c "
                "JOIN marketing_assets a ON a.campaign_id=c.id "
                "WHERE c.slug=? AND a.slug=?", (campaign_slug, asset_slug)
            )).fetchone()
            if not row:
                return RedirectResponse(url="/", status_code=302)
            if check_rate_limit(get_client_ip(r), "marketing_click", 30, 60):
                await d.execute(
                    "INSERT INTO marketing_clicks (campaign_id, asset_id, event_type, referrer, user_agent) VALUES (?, ?, ?, ?, ?)",
                    (row[0], row[2], "telegram_click", str(r.headers.get("referer", ""))[:2000], str(r.headers.get("user-agent", ""))[:500]),
                )
                await d.commit()
        return RedirectResponse(url=row[1], status_code=307)

    @app.get("/go/{campaign_slug}/{asset_slug}", response_class=HTMLResponse)
    async def marketing_landing(campaign_slug: str, asset_slug: str, r: Request):
        async with db.connect() as d:
            row = await (await d.execute(
                "SELECT c.id, c.name, c.destination_url, a.id FROM marketing_campaigns c "
                "JOIN marketing_assets a ON a.campaign_id=c.id "
                "WHERE c.slug=? AND a.slug=?", (campaign_slug, asset_slug)
            )).fetchone()
            if not row:
                return RedirectResponse(url="/", status_code=302)
            if check_rate_limit(get_client_ip(r), "marketing_click", 30, 60):
                await d.execute(
                    "INSERT INTO marketing_clicks (campaign_id, asset_id, event_type, referrer, user_agent) VALUES (?, ?, ?, ?, ?)",
                    (row[0], row[3], "landing_view", str(r.headers.get("referer", ""))[:2000], str(r.headers.get("user-agent", ""))[:500]),
                )
                await d.commit()
        return templates.TemplateResponse(r, "marketing_landing.html", {
            "request": r, "campaign_name": row[1],
            "destination_url": f"/go/{campaign_slug}/{asset_slug}/click",
        })

    @app.get("/go/{campaign_slug}/{asset_slug}/click")
    async def marketing_click(campaign_slug: str, asset_slug: str, r: Request):
        return await _marketing_destination(campaign_slug, asset_slug, r)
