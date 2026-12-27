from app.routers.shared import (
    HTMLResponse,
    RedirectResponse,
    Request,
    client_activity_sort_key,
    db,
    json,
    logger,
    parse_hs_time,
    protocols,
    templates,
    usage_tracker,
)
from .common import build_protocol_summary
from app import mtproxy
from app.routers._shared.tg_proxies import PROXY_SELECT, _decorate_proxy


def register(app):
    @app.get("/clients", response_class=HTMLResponse)
    async def clients_list(r: Request, sort_by: str = "active"):
        """List all active clients with optional sorting.

        Args:
            r: FastAPI request object
            sort_by: Sort field (allowed values: name, ip, active)
        """
        # Whitelist validation для предотвращения injection через sort_by
        allowed_sort_fields = {"name", "ip", "active"}
        if sort_by not in allowed_sort_fields:
            sort_by = "active"  # default fallback

        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)

        try:
            usage_by_id = await usage_tracker.current()
        except Exception as exc:
            logger.warning("[USAGE] current state unavailable on clients page: %s", exc)
            try:
                usage_by_id = await usage_tracker.totals()
            except Exception as totals_exc:
                logger.error(
                    "[USAGE] stored totals unavailable on clients page: %s", totals_exc
                )
                usage_by_id = {}

        async with db.connect() as d:
            rows = await (
                await d.execute(
                    "SELECT id, name, type, config, client_pubkey, ip_address, created_at, is_active, first_seen, tg_id FROM clients WHERE is_active=1 ORDER BY created_at DESC"
                )
            ).fetchall()

            # Получаем профили AmneziaWG для dropdown в форме добавления
            awg_profiles = await protocols.get_profiles(
                d, protocol="amneziawg", force_refresh=True
            )

            # Access is rendered by owner, so MTProxy keys must enter the same
            # payload as VPN clients instead of living in a second registry.
            proxy_rows = await (
                await d.execute(
                    PROXY_SELECT
                    + "WHERE p.status='active' ORDER BY p.created_at DESC"
                )
            ).fetchall()
            proxies_by_tg_id = {}
            for proxy_row in proxy_rows:
                proxy_link = mtproxy.build_proxy_link(
                    proxy_row[5], proxy_row[6], proxy_row[7], proxy_row[8], proxy_row[9]
                )
                proxy = _decorate_proxy(
                    {
                        "id": proxy_row[0],
                        "tg_id": proxy_row[1],
                        "username": proxy_row[2],
                        "first_name": proxy_row[3],
                        "name": proxy_row[4],
                        "endpoint": proxy_row[5],
                        "port": proxy_row[6],
                        "mode": proxy_row[7],
                        "secret_hex": proxy_row[8],
                        "tls_domain": proxy_row[9],
                        "max_conns": proxy_row[10],
                        "quota_bytes": int(proxy_row[11] or 0),
                        "expires_at": proxy_row[12],
                        "status": proxy_row[13],
                        "note": proxy_row[14],
                        "curr_connects": int(proxy_row[15] or 0),
                        "last_seen_at": proxy_row[16],
                        "created_at": proxy_row[17],
                        "revoked_at": proxy_row[18],
                        "total_octets": int(proxy_row[19] or 0),
                        "total_connects": int(proxy_row[20] or 0),
                        "server_name": proxy_row[21],
                        "link": proxy_link,
                        "tme_link": mtproxy.build_proxy_link(
                            proxy_row[5],
                            proxy_row[6],
                            proxy_row[7],
                            proxy_row[8],
                            proxy_row[9],
                            tme=True,
                        ),
                    }
                )
                proxies_by_tg_id.setdefault(proxy_row[1], []).append(proxy)

            # Batch-запрос владельцев (устраняет N+1 проблему)
            all_tg_ids = list(
                {c[9] for c in rows if c[9]}
                | set(proxies_by_tg_id)
            )
            owner_map = {}
            subscription_map = {}
            if all_tg_ids:
                placeholders = ", ".join(f"${i + 1}" for i in range(len(all_tg_ids)))
                # Используем параметризованный запрос для предотвращения SQL injection
                # placeholders are generated locally; all user values remain bound parameters.
                query = f"SELECT tg_id, username, first_name, sub_token FROM tg_users WHERE tg_id IN ({placeholders})"  # nosec
                owner_rows = await (
                    await d.execute(query, tuple(all_tg_ids))
                ).fetchall()
                for orow in owner_rows:
                    if orow[0]:
                        owner_map[orow[0]] = {
                            "label": (
                                f"@{str(orow[1]).lstrip('@')}"
                                if orow[1]
                                else orow[2] or f"пользователь · ID {orow[0]}"
                            ),
                            "username": orow[1] or "",
                            "first_name": orow[2] or "",
                        }
                        subscription_map[orow[0]] = bool(orow[3])

            types_by_tg_id = {}
            for row in rows:
                row_tg_id = row[9]
                if row_tg_id:
                    types_by_tg_id.setdefault(row_tg_id, set()).add(row[2])

            clients = []
            for c in rows:
                (
                    cid,
                    name,
                    ctype,
                    cfg,
                    pubkey,
                    ip,
                    created,
                    active,
                    first_seen,
                    tg_id,
                ) = c
                stored_usage = usage_by_id.get(cid, {})
                real_ip = stored_usage.get("last_ip") or None
                last_seen = stored_usage.get("last_handshake", "never")
                if last_seen == "never" and stored_usage.get("last_seen_at"):
                    last_seen = stored_usage["last_seen_at"].strftime(
                        "%Y-%m-%d %H:%M:%S"
                    )
                if last_seen == "never" and (first_seen or created):
                    last_seen = "активирован " + str(first_seen or created)
                s = {
                    "online": bool(stored_usage.get("online", False)),
                    "rx": stored_usage.get("rx", "0 B"),
                    "tx": stored_usage.get("tx", "0 B"),
                    "last_handshake": last_seen,
                }

                # Fallback на внутренний IP из БД только если нет реального
                # Never present a stored/configured address as a current peer
                # IP. Only usage telemetry is a live observation.
                display_ip = real_ip or "—"

                owner_data = owner_map.get(tg_id, {}) if tg_id else {}
                owner = owner_data.get("label", "служебные ключи")
                config_sub_token = ""
                try:
                    config_data = json.loads(cfg) if isinstance(cfg, str) else cfg
                    if isinstance(config_data, dict):
                        config_sub_token = str(config_data.get("sub_token") or "")
                except (TypeError, json.JSONDecodeError):
                    pass
                has_happ_subscription = bool(
                    subscription_map.get(tg_id)
                    or config_sub_token
                    or ctype in ("hysteria", "multi")
                )
                protocol_summary = build_protocol_summary(
                    ctype,
                    types_by_tg_id.get(tg_id),
                    has_happ_subscription,
                )

                clients.append(
                    {
                        "id": cid,
                        "name": name,
                        "type": ctype,
                        "config": cfg,
                        "ip": display_ip,
                        "active": s.get("online", False),
                        "rx": s.get("rx", "0 B"),
                        "tx": s.get("tx", "0 B"),
                        "last_seen": s.get("last_handshake", "never"),
                        "first_seen": first_seen or created,
                        "hs_time": parse_hs_time(s.get("last_handshake", "never")),
                        "owner": owner,
                        "tg_id": tg_id,
                        "real_ip": real_ip,
                        "internal_ip": ip or "—",
                        "protocols": protocol_summary,
                        "protocol_labels": ", ".join(
                            item["label"] for item in protocol_summary
                        ),
                    }
                )

            try:
                if sort_by == "name":
                    clients.sort(key=lambda x: x["name"].lower())
                elif sort_by == "ip":
                    clients.sort(key=lambda x: x["ip"])
                else:
                    clients.sort(key=client_activity_sort_key)
            except Exception as e:
                logger.error(f"[SORT ERROR] {e}")

            # One operator tile per owner. Unowned/admin keys stay separate so
            # unrelated technical credentials are never merged into one person.
            groups_by_key = {}
            for client in clients:
                group_key = (
                    f"tg:{client['tg_id']}"
                    if client.get("tg_id")
                    else f"admin:{client['id']}"
                )
                group = groups_by_key.setdefault(
                    group_key,
                    {
                        "key": group_key,
                        "tg_id": client.get("tg_id"),
                        "owner": client["owner"],
                        "username": owner_map.get(client.get("tg_id"), {}).get(
                            "username", ""
                        ),
                        "first_name": owner_map.get(client.get("tg_id"), {}).get(
                            "first_name", ""
                        ),
                        "clients": [],
                        "proxies": [],
                    },
                )
                group["clients"].append(client)

            for tg_id, proxy_items in proxies_by_tg_id.items():
                group_key = f"tg:{tg_id}"
                owner_data = owner_map.get(tg_id, {})
                group = groups_by_key.setdefault(
                    group_key,
                    {
                        "key": group_key,
                        "tg_id": tg_id,
                        "owner": owner_data.get("label", f"пользователь · ID {tg_id}"),
                        "username": owner_data.get("username", ""),
                        "first_name": owner_data.get("first_name", ""),
                        "clients": [],
                        "proxies": [],
                    },
                )
                group["proxies"].extend(proxy_items)

            user_groups = []
            for group in groups_by_key.values():
                protocol_items = []
                seen_protocols = set()
                for client in group["clients"]:
                    for protocol in client["protocols"]:
                        if protocol["key"] not in seen_protocols:
                            seen_protocols.add(protocol["key"])
                            protocol_items.append(protocol)
                if group["proxies"]:
                    protocol_items.append({"key": "mtproxy", "label": "MTProxy"})
                group["protocols"] = protocol_items
                group["key_count"] = len(group["clients"]) + len(group["proxies"])
                group["online"] = any(
                    client["active"] for client in group["clients"]
                ) or any(proxy["curr_connects"] > 0 for proxy in group["proxies"])
                group["search"] = " ".join(
                    [
                        group["owner"],
                        group["username"],
                        group["first_name"],
                        *(client["name"] for client in group["clients"]),
                        *(proxy["name"] for proxy in group["proxies"]),
                        *(protocol["label"] for protocol in protocol_items),
                    ]
                )
                user_groups.append(group)
            user_groups.sort(
                key=lambda item: (
                    not item["online"],
                    -max(
                        [client["hs_time"] for client in item["clients"]]
                        or [0]
                    ),
                    item["owner"].lower(),
                )
            )

            sess = db.get_session(r)
            csrf = sess.get("csrf", "") if sess else ""

            json_data = [
                {
                    "id": c["id"],
                    "name": c["name"],
                    "type": c["type"],
                    "active": c["active"],
                    "rx": c["rx"],
                    "tx": c["tx"],
                    "last_seen": c["last_seen"],
                    "config": str(c.get("config", "") or ""),
                    "csrf": csrf,
                    "protocols": c["protocol_labels"],
                }
                for c in clients
            ]

            return templates.TemplateResponse(
                r,
                "clients.html",
                {
                    "request": r,
                    "clients": clients,
                    "user_groups": user_groups,
                    "json_clients_data": json_data,
                    "sort_by": sort_by,
                    "csrf_token": csrf,
                    "awg_profiles": awg_profiles,
                },
            )
