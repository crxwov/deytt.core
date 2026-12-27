from app.routers.shared import (
    Form,
    HTMLResponse,
    RedirectResponse,
    Request,
    check_rate_limit,
    datetime,
    db,
    get_client_ip,
    hashlib,
    logger,
    protocols,
    re,
    settings,
    trigger_xray_sync,
)
import hmac

from app._protocols.awg import awg_ip_allocation_lock
from app.awg_config import STANDARD_AWG_PORT
from app.routers._shared.admin import is_owner_role



def register(app):
    @app.post("/client/add", response_class=HTMLResponse)
    async def add_client(
        r: Request,
        name: str = Form(...),
        client_type: str = Form(...),
        profile_id: str = Form(""),
        csrf_token: str = Form(""),
    ):
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)

        sess = db.get_session(r)
        if not sess or not is_owner_role(sess.get("role", "")):
            return RedirectResponse(
                url="/clients?error=нужны%20права%20администратора", status_code=302
            )
        if not hmac.compare_digest(str(csrf_token or ""), str(sess.get("csrf") or "")):
            return RedirectResponse(
                url="/clients?error=сессия%20устарела", status_code=302
            )

        if not check_rate_limit(
            get_client_ip(r),
            "add_client",
            settings.rate_limit_add,
            settings.rate_limit_period,
        ):
            return RedirectResponse(url="/clients", status_code=302)

        # Парсим profile_id
        pid = int(profile_id) if profile_id and profile_id.isdigit() else None

        async with db.connect() as d:
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            pub = ""
            awg_port = STANDARD_AWG_PORT
            awg_peer_added = False
            db_inserted = False
            try:
                if client_type == "wireguard":
                    awg_port = STANDARD_AWG_PORT
                    if pid:
                        profile = await protocols.get_profile_by_id(d, pid)
                        if profile:
                            awg_port = profile.get("port", STANDARD_AWG_PORT)
                    async with awg_ip_allocation_lock(d, awg_port):
                        cfg, pub, ip = await protocols.generate_amneziawg(
                            name, d, profile_id=pid
                        )
                        if not re.match(r"^[A-Za-z0-9+/=]{43,44}$", pub):
                            raise Exception("Invalid pubkey")
                        await d.execute(
                            "INSERT INTO clients (name, type, config, client_pubkey, ip_address, created_at, first_seen, is_active, tg_id) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
                            (name, client_type, cfg, pub or "", ip, ts, "never", None),
                        )
                        await d.commit()
                        db_inserted = True
                    if not await protocols.add_awg_peer(pub, ip, port=awg_port):
                        raise Exception(
                            f"Failed to write to AWG interface (port {awg_port})"
                        )
                    awg_peer_added = True
                    if awg_port == STANDARD_AWG_PORT:
                        await protocols.validate_standard_awg_for_issue(cfg, pub)
                elif client_type == "hysteria":
                    # Hysteria2 подписка через токен (для Happ/Hiddify)
                    logger.info(
                        f"[ADD CLIENT] Generating hysteria subscription for '{name}'"
                    )
                    server_host = (
                        await db.get_active_server_host()
                        or settings.server_url.replace("https://", "")
                    )
                    try:
                        hysteria_data = await protocols.generate_hysteria_subscription(
                            name, server_host, d
                        )
                        logger.info(
                            "[ADD CLIENT] Hysteria subscription generated for '%s'",
                            name,
                        )
                    except Exception as gen_err:
                        logger.error(
                            f"[ADD CLIENT] Hysteria generation error: {gen_err}"
                        )
                        raise

                    if not hysteria_data.get("sub_token"):
                        raise Exception(
                            "Hysteria subscription generation failed: no sub_token"
                        )

                    import json as json_mod

                    sub_token_val = hysteria_data.get("sub_token", "")
                    cfg = json_mod.dumps(
                        {
                            "sub_token": sub_token_val,
                            "hysteria_sub_url": hysteria_data.get(
                                "hysteria_sub_url", ""
                            ),
                        }
                    )

                    # Создаём запись в tg_users для admin-клиента, чтобы auth endpoint
                    # мог надёжно находить sub_token. Используем отрицательный tg_id.
                    # Это решает проблему "ssl/tls handshake error" при подключении.
                    # FIX: используем детерминированный хеш вместо hash() (который рандомизирован)
                    admin_tg_id = -(
                        abs(int(hashlib.sha256(name.encode()).hexdigest(), 16))
                        % 999999999
                        + 1
                    )
                    existing_user = await (
                        await d.execute(
                            "SELECT tg_id FROM tg_users WHERE sub_token=$1",
                            (sub_token_val,),
                        )
                    ).fetchone()
                    if not existing_user:
                        await d.execute(
                            """INSERT INTO tg_users (tg_id, username, sub_token, registered_at)
                               VALUES ($1, $2, $3, $4)
                               ON CONFLICT (tg_id) DO UPDATE SET sub_token=EXCLUDED.sub_token
                               WHERE tg_users.tg_id < 0""",
                            (admin_tg_id, f"admin_{name}", sub_token_val, ts),
                        )
                        logger.info(
                            "[ADD CLIENT] Created tg_users entry for admin client '%s' (tg_id=%s)",
                            name, admin_tg_id,
                        )

                    pub = ""
                    ip = ""
                else:
                    raise Exception("Unknown type")

                # Для hysteria-клиентов проставляем tg_id для связи с tg_users
                if not db_inserted:
                    client_tg_id = admin_tg_id if client_type == "hysteria" else None
                    ts_str = ts
                    await d.execute(
                        "INSERT INTO clients (name, type, config, client_pubkey, ip_address, created_at, first_seen, is_active, tg_id) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
                        (
                            name,
                            client_type,
                            cfg,
                            pub or "",
                            ip,
                            ts_str,
                            "never",
                            client_tg_id,
                        ),
                    )
                    await d.commit()
                    db_inserted = True
                trigger_xray_sync()
                profile_info = f" (profile_id={pid})" if pid else ""
                logger.info(
                    f"[CLIENT] Created new {client_type} client '{name}' (IP: {ip}){profile_info}"
                )
            except Exception as e:
                if db_inserted:
                    try:
                        await d.execute("UPDATE clients SET is_active=0 WHERE name=?", (name,))
                        await d.commit()
                    except Exception as db_cleanup_err:
                        logger.critical(
                            "[ADD CLIENT ROLLBACK] Failed to deactivate DB row for '%s': %s",
                            name, db_cleanup_err,
                        )
                if awg_peer_added:
                    removed = await protocols.remove_awg_peer(pub, port=awg_port)
                    if not removed:
                        logger.critical(
                            "[ADD CLIENT ROLLBACK] Failed to remove orphan AWG peer %s...",
                            pub[:8],
                        )
                logger.error(f"[ADD CLIENT ERROR] {e}", exc_info=True)
                return RedirectResponse(
                    url="/clients?error=failed_to_add_client", status_code=302
                )

            return RedirectResponse(url="/clients?success=1", status_code=302)

    @app.post("/client/delete/{client_id}")
    async def delete_client(client_id: int, r: Request, csrf_token: str = Form("")):
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)
        sess = db.get_session(r)
        if not sess or not is_owner_role(sess.get("role", "")):
            return RedirectResponse(
                url="/clients?error=нужны%20права%20администратора", status_code=302
            )
        if not hmac.compare_digest(str(csrf_token or ""), str(sess.get("csrf") or "")):
            return RedirectResponse(
                url="/clients?error=сессия%20устарела", status_code=302
            )

        try:
            async with db.connect() as d:
                row = await (
                    await d.execute(
                        "SELECT client_pubkey, type, config, tg_id FROM clients WHERE id=?",
                        (client_id,),
                    )
                ).fetchone()
                if row:
                    client_uuid, ctype, _cfg, tg_id = row[0], row[1], row[2], row[3]

                    # Безопасное удаление AWG peer с обработкой ошибок
                    if ctype == "multi":
                        # Для multi: удаляем AWG peer по pubkey
                        if client_uuid:
                            for port in [51820, 51821, 51822, 51823]:
                                try:
                                    await protocols.remove_awg_peer(
                                        client_uuid.strip(), port=port
                                    )
                                except Exception as e:
                                    logger.warning(
                                        f"[CLIENT DELETE] Failed to remove AWG peer on port {port}: {e}"
                                    )
                    elif ctype in ("wireguard", "wireguard31") and client_uuid:
                        # Удаляем из всех возможных AWG интерфейсов
                        for port in [51820, 51821, 51822, 51823]:
                            try:
                                await protocols.remove_awg_peer(
                                    client_uuid.strip(), port=port
                                )
                            except Exception as e:
                                logger.warning(
                                    f"[CLIENT DELETE] Failed to remove AWG peer on port {port}: {e}"
                                )

                    # Для ВСЕХ типов клиентов: блокируем пользователя если это последний клиент
                    if tg_id:
                        try:
                            # Проверяем, есть ли у пользователя другие активные клиенты
                            other_clients = await (
                                await d.execute(
                                    "SELECT COUNT(*) FROM clients WHERE tg_id=? AND is_active=1 AND id!=?",
                                    (tg_id, client_id),
                                )
                            ).fetchone()

                            if not other_clients or other_clients[0] == 0:
                                # Это последний клиент — блокируем пользователя
                                import time as time_mod

                                blocked_ts = time_mod.strftime("%Y-%m-%d %H:%M:%S")
                                await d.execute(
                                    "UPDATE tg_users SET blocked_at = ? WHERE tg_id = ?",
                                    (blocked_ts, tg_id),
                                )
                                logger.info(
                                    f"[CLIENT] Blocked user tg_id={tg_id} at {blocked_ts} (last client deleted)"
                                )
                            else:
                                logger.info(
                                    f"[CLIENT] Kept sub_token for tg_id={tg_id} ({other_clients[0]} other active clients)"
                                )
                        except Exception as e:
                            logger.error(
                                f"[CLIENT DELETE] Failed to block user tg_id={tg_id}: {e}"
                            )

                    await d.execute("DELETE FROM clients WHERE id=?", (client_id,))
                    await d.commit()
                    trigger_xray_sync()
                    logger.info(f"[CLIENT] Deleted client id={client_id} type={ctype}")
                else:
                    logger.warning(f"[CLIENT DELETE] Client id={client_id} not found")
        except Exception as e:
            logger.error(f"[CLIENT DELETE] Error deleting client id={client_id}: {e}")
            import traceback

            traceback.print_exc()

        return RedirectResponse(url="/clients", status_code=302)
