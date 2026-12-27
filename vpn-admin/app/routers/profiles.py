"""Route group extracted from the legacy admin router: profiles."""

from .shared import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Request,
    StarletteResponse,
    _admin_api_guard,
    db,
    json,
    logger,
    protocols,
    re,
    templates,
)
from app.promo_rewards import PROMO_TARIFFS, normalize_promo_reward


def register(app):
    @app.get("/promos", response_class=HTMLResponse)
    async def promos_page(r: Request):
        """Список всех существующих промокодов и форма генерации."""
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)
        sess = db.get_session(r)
        async with db.connect() as d:
            rows = await (await d.execute(
                "SELECT id, code, reward_type, reward_value, reward_tariff_code, "
                "max_uses, used_count, is_active, created_at, discount_percent, expires_at "
                "FROM promo_codes ORDER BY created_at DESC, id DESC"
            )).fetchall()
        promos = [
            {
                "id": row[0], "code": row[1], "reward_type": row[2],
                "reward_value": row[3], "reward_tariff_code": row[4],
                "max_uses": row[5], "used_count": row[6],
                "is_active": bool(row[7]), "created_at": row[8],
                "discount_percent": row[9], "expires_at": row[10],
            }
            for row in rows
        ]
        return templates.TemplateResponse(r, "promos.html", {
            "request": r,
            "promos": promos,
            "promo_tariffs": PROMO_TARIFFS,
            "csrf_token": sess.get("csrf", "") if sess else "",
        }, headers={"Cache-Control": "no-store"})

    @app.post("/api/promos")
    async def create_promo(r: Request):
        """Создаёт нормализованный промокод с заданными ограничениями."""
        _, error = _admin_api_guard(r)
        if error:
            return error

        body = await r.json()
        code = str(body.get("code", "")).strip().upper()
        reward_type = str(body.get("reward_type", "months")).strip()
        reward_value = body.get("reward_value")
        reward_tariff_code = body.get("reward_tariff_code")
        discount_percent = body.get("discount_percent")
        expires_at = body.get("expires_at")
        max_uses = body.get("max_uses")

        if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code):
            return JSONResponse(
                {"error": "код: 3–32 символа, латиница, цифры, _ или -"},
                status_code=400,
            )
        try:
            reward = normalize_promo_reward(
                reward_type, reward_value, reward_tariff_code, discount_percent
            )
            reward_type = reward["reward_type"]
            reward_value = reward["reward_value"]
            reward_tariff_code = reward["reward_tariff_code"]
            discount_percent = reward.get("discount_percent", 0)
            max_uses = None if max_uses in (None, "", 0, "0") else int(max_uses)
            if expires_at:
                from datetime import datetime
                expires_at = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
                if expires_at.tzinfo:
                    from datetime import timezone
                    expires_at = expires_at.astimezone(timezone.utc).replace(tzinfo=None)
            if reward_type in {"discount", "trial_discount"} and not expires_at:
                raise ValueError("для промокода со скидкой укажите дату окончания")
            if expires_at:
                from datetime import datetime, timezone
                now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
                if expires_at <= now_utc:
                    raise ValueError("дата окончания должна быть в будущем")
        except (TypeError, ValueError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if max_uses is not None and not 1 <= max_uses <= 1_000_000:
            return JSONResponse({"error": "лимит активаций вне допустимого диапазона"}, status_code=400)

        try:
            async with db.connect() as d:
                await d.execute(
                    "INSERT INTO promo_codes "
                    "(code, reward_type, reward_value, reward_tariff_code, max_uses, "
                    "discount_percent, expires_at, is_active) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, TRUE)",
                    (code, reward_type, reward_value, reward_tariff_code, max_uses,
                     discount_percent, expires_at),
                )
            return JSONResponse({"ok": True, "message": "промокод создан"}, status_code=201)
        except Exception as exc:
            logger.error("[PROMOS] create failed: %s", exc)
            return JSONResponse({"error": "не удалось создать промокод"}, status_code=409)

    @app.patch("/api/promos/{promo_id}")
    async def update_promo(promo_id: int, r: Request):
        """Включает или приостанавливает промокод без потери статистики."""
        _, error = _admin_api_guard(r)
        if error:
            return error

        body = await r.json()
        is_active = body.get("is_active")
        if not isinstance(is_active, bool):
            return JSONResponse({"error": "is_active должен быть boolean"}, status_code=400)

        async with db.connect() as d:
            row = await (await d.execute(
                "SELECT id FROM promo_codes WHERE id=?", (promo_id,)
            )).fetchone()
            if not row:
                return JSONResponse({"error": "промокод не найден"}, status_code=404)
            await d.execute(
                "UPDATE promo_codes SET is_active=? WHERE id=?",
                (is_active, promo_id),
            )

        state = "активирован" if is_active else "приостановлен"
        return JSONResponse({"ok": True, "message": f"промокод {state}"})

    @app.delete("/api/promos/{promo_id}")
    async def delete_promo(promo_id: int, r: Request):
        """Удаляет промокод и связанные записи активаций после подтверждения в UI."""
        sess, error = _admin_api_guard(r)
        if error:
            return error

        async with db.connect() as d:
            row = await (await d.execute(
                "DELETE FROM promo_codes WHERE id=? RETURNING code, used_count",
                (promo_id,),
            )).fetchone()
            if not row:
                return JSONResponse({"error": "промокод не найден"}, status_code=404)
            await d.commit()

        logger.warning(
            "[PROMOS] Promo deleted by admin_id=%s: code=%s, redemptions=%s",
            sess.get("user_id", "unknown"), row[0], row[1] or 0,
        )
        return JSONResponse({"ok": True, "message": f"промокод {row[0]} удалён"})

    @app.post("/api/promos/{promo_id}/toggle")
    async def toggle_promo(promo_id: int, r: Request):
        """Совместимый маршрут для старого интерфейса промокодов."""
        _, error = _admin_api_guard(r)
        if error:
            return error
        async with db.connect() as d:
            row = await (await d.execute(
                "UPDATE promo_codes SET is_active=NOT is_active WHERE id=? RETURNING is_active",
                (promo_id,),
            )).fetchone()
            if not row:
                return JSONResponse({"error": "промокод не найден"}, status_code=404)
            await d.commit()
        return JSONResponse({"id": promo_id, "is_active": bool(row[0])})

    @app.get("/profiles", response_class=HTMLResponse)
    async def profiles_page(r: Request):
        """Страница управления профилями обхода"""
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)

        async with db.connect() as d:
            hysteria_profiles = await protocols.get_profiles(d, protocol="hysteria2", force_refresh=True)
            awg_profiles = await protocols.get_profiles(d, protocol="amneziawg", force_refresh=True)

        sess = db.get_session(r)
        return templates.TemplateResponse(r, "profiles.html", {
            "request": r,
            "hysteria_profiles": hysteria_profiles,
            "awg_profiles": awg_profiles,
            "csrf_token": sess.get("csrf", "") if sess else ""
        })

    @app.get("/api/profiles")
    async def api_profiles_list(r: Request, protocol: str = None):
        """API: список профилей"""
        if not db.check_auth(r):
            return StarletteResponse(b"unauthorized", status_code=401)

        async with db.connect() as d:
            profiles = await protocols.get_profiles(d, protocol=protocol, force_refresh=True)

        return {"profiles": profiles}

    @app.post("/api/profiles")
    async def api_profile_create(r: Request):
        """API: создание профиля"""
        _, error = _admin_api_guard(r)
        if error:
            return error

        try:
            body = await r.json()
            protocol = body.get("protocol")
            name = body.get("name")
            display_name = body.get("display_name")
            description = body.get("description", "")
            config_json = body.get("config_json")
            port = body.get("port")

            if not all([protocol, name, display_name, config_json, port]):
                return JSONResponse({"error": "Missing required fields"}, status_code=400)

            try:
                json.loads(config_json) if isinstance(config_json, str) else config_json
            except json.JSONDecodeError:
                return JSONResponse({"error": "Invalid config_json"}, status_code=400)

            async with db.connect() as d:
                profile_id = await protocols.create_profile(
                    d, protocol, name, display_name, description,
                    json.dumps(config_json) if not isinstance(config_json, str) else config_json,
                    int(port)
                )

            if profile_id:
                logger.info(f"[PROFILES] Created new profile '{name}' (id={profile_id})")
                return JSONResponse({"id": profile_id, "message": "Profile created"})
            return JSONResponse({"error": "Failed to create profile"}, status_code=500)

        except Exception as e:
            logger.error(f"[PROFILES] Create error: {e}")
            return JSONResponse({"error": "Internal server error"}, status_code=500)

    @app.put("/api/profiles/{profile_id}")
    async def api_profile_update(profile_id: int, r: Request):
        """API: обновление профиля"""
        _, error = _admin_api_guard(r)
        if error:
            return error

        try:
            body = await r.json()

            update_data = {}
            for field in ["display_name", "description", "config_json", "port", "is_active"]:
                if field in body:
                    update_data[field] = body[field]

            if "config_json" in update_data and not isinstance(update_data["config_json"], str):
                update_data["config_json"] = json.dumps(update_data["config_json"])

            async with db.connect() as d:
                success = await protocols.update_profile(d, profile_id, **update_data)

            if success:
                logger.info(f"[PROFILES] Updated profile id={profile_id}")
                return JSONResponse({"message": "Profile updated"})
            return JSONResponse({"error": "Failed to update profile"}, status_code=500)

        except Exception as e:
            logger.error(f"[PROFILES] Update error: {e}")
            return JSONResponse({"error": "Internal server error"}, status_code=500)

    @app.delete("/api/profiles/{profile_id}")
    async def api_profile_delete(profile_id: int, r: Request):
        """API: удаление профиля"""
        _, error = _admin_api_guard(r)
        if error:
            return error

        async with db.connect() as d:
            success = await protocols.delete_profile(d, profile_id)

        if success:
            logger.info(f"[PROFILES] Deleted profile id={profile_id}")
            return JSONResponse({"message": "Profile deleted"})
        return JSONResponse({"error": "Failed to delete profile"}, status_code=500)

    # ============================================
    # Безопасный endpoint подписки через токен
    # ВНИМАНИЕ: Endpoint /sub/{tg_id} УДАЛЁН по соображениям безопасности!
    # Используйте только /sub/token/{token} с рандомным токеном.
    # ============================================
