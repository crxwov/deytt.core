from app.routers.shared import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Request,
    _admin_api_guard,
    db,
    logger,
)


def register(app):
    @app.get("/tg-users", response_class=HTMLResponse)
    async def tg_users_list(r: Request):
        """Совместимый адрес старого списка без прежнего N+1-запроса."""
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)
        return RedirectResponse(url="/users", status_code=308)

    @app.post("/api/users/{tg_id}/role")
    async def change_user_role(tg_id: int, r: Request):
        """API: смена роли пользователя (family/admin/user)"""
        _, error = _admin_api_guard(r)
        if error:
            return error

        try:
            body = await r.json()
            new_role = body.get("role", "")

            if new_role not in ("user", "family", "admin"):
                return JSONResponse(
                    {"error": "Invalid role. Must be: user, family, admin"},
                    status_code=400,
                )

            async with db.connect() as d:
                user_row = await (
                    await d.execute(
                        "SELECT tg_id, role FROM tg_users WHERE tg_id=?", (tg_id,)
                    )
                ).fetchone()

                if not user_row:
                    return JSONResponse({"error": "User not found"}, status_code=404)

                old_role = user_row[1] or "user"
                await d.execute(
                    "UPDATE tg_users SET role=? WHERE tg_id=?", (new_role, tg_id)
                )
                await d.commit()

                logger.info(
                    f"[ROLES] Changed role for tg_id={tg_id}: {old_role} -> {new_role}"
                )
                return JSONResponse(
                    {
                        "message": f"Role changed: {old_role} -> {new_role}",
                        "old_role": old_role,
                        "new_role": new_role,
                    }
                )

        except Exception as e:
            logger.error(f"[ROLES] Error setting role: {e}")
            return JSONResponse({"error": "Internal server error"}, status_code=500)

    # ============================================
    # Профили обхода (Obfuscation Profiles)
    # ============================================
