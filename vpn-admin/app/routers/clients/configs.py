from app.routers.shared import (
    JSONResponse,
    Request,
    StarletteResponse,
    db,
    json,
    logger,
    protocols,
    re,
    settings,
    urllib,
)
from app.awg_config import awg31_validation_errors


def register(app):
    @app.get("/client/{client_id}/config")
    async def get_config(client_id: int, r: Request):
        if not db.check_auth(r):
            return StarletteResponse(
                b"unauthorized", status_code=401, media_type="text/plain"
            )

        async with db.connect() as d:
            row = await (
                await d.execute(
                    "SELECT name, config, type, client_pubkey FROM clients WHERE id=?",
                    (client_id,),
                )
            ).fetchone()
            if not row:
                return StarletteResponse(
                    b"not found", status_code=404, media_type="text/plain"
                )

            name, cfg, ctype, client_pubkey = row
            safe = re.sub(r"[^a-zA-Z0-9_-]", "_", name) or "config"
            utf8 = urllib.parse.quote(name)

            if ctype in ("wireguard", "wireguard31"):
                try:
                    if ctype == "wireguard31":
                        if awg31_validation_errors(cfg):
                            raise ValueError("invalid AWG 3.1 config")
                    else:
                        await protocols.validate_standard_awg_for_issue(
                            cfg, str(client_pubkey or "")
                        )
                except Exception as exc:
                    logger.error("[AWG CONFIG] Refusing invalid config: %s", exc)
                    return StarletteResponse(
                        b"configuration unavailable",
                        status_code=503,
                        media_type="text/plain",
                    )

            if ctype == "multi":
                # Для multi: возвращаем AmneziaWG .conf часть
                try:
                    multi_data = json.loads(cfg) if isinstance(cfg, str) else cfg
                    awg_cfg = multi_data.get("amneziawg", "")
                    if awg_cfg:
                        content = awg_cfg.encode("utf-8")
                        ext = "conf"
                    else:
                        # Fallback: возвращаем hysteria URIs
                        hy_cfg = multi_data.get("hysteria", "")
                        content = hy_cfg.encode("utf-8") if hy_cfg else b"# No config"
                        ext = "txt"
                except (json.JSONDecodeError, TypeError):
                    content = (
                        cfg.encode("utf-8")
                        if isinstance(cfg, str)
                        else str(cfg).encode("utf-8")
                    )
                    ext = "txt"
            else:
                content = (
                    cfg.encode("utf-8")
                    if isinstance(cfg, str)
                    else str(cfg).encode("utf-8")
                )
                ext = "txt" if ctype in ("vless", "hysteria") else "conf"

            return StarletteResponse(
                content=content,
                status_code=200,
                media_type="text/plain; charset=utf-8",
                headers={
                    "Content-Disposition": f"attachment; filename=\"{safe}.{ext}\"; filename*=UTF-8''{utf8}.{ext}",
                    "Cache-Control": "no-cache, no-store, must-revalidate",
                    "X-Content-Type-Options": "nosniff",
                },
            )

    @app.get("/client/{client_id}/vpn-key")
    async def get_vpn_key(client_id: int, r: Request):
        """Возвращает vpn:// ключ для AmneziaVPN (zlib + base64).

        Для wireguard/multi клиентов: парсит AWG .conf → JSON → zlib → base64 → vpn://
        Для hysteria клиентов: возвращает hy2:// URI как есть.
        """
        if not db.check_auth(r):
            return JSONResponse({"error": "unauthorized"}, status_code=401)

        async with db.connect() as d:
            row = await (
                await d.execute(
                    "SELECT name, config, type, client_pubkey FROM clients WHERE id=?",
                    (client_id,),
                )
            ).fetchone()
            if not row:
                return JSONResponse({"error": "not found"}, status_code=404)

            name, cfg, ctype, client_pubkey = row

            try:
                if ctype in ("wireguard", "wireguard31"):
                    if ctype == "wireguard31":
                        if awg31_validation_errors(cfg):
                            raise ValueError("invalid AWG 3.1 config")
                    else:
                        await protocols.validate_standard_awg_for_issue(
                            cfg, str(client_pubkey or "")
                        )
                    # Парсим AWG .conf → vpn:// ключ
                    with open(settings.server_endpoint) as f:
                        ep = f.read().strip()
                    srv_ip = ep.split(":")[0] if ":" in ep else ep

                    # Определяем порт из конфига
                    port = 51820
                    for line in cfg.split("\n"):
                        if line.strip().startswith("Endpoint"):
                            ep_val = line.split("=", 1)[1].strip()
                            if ":" in ep_val:
                                port = int(ep_val.rsplit(":", 1)[1])
                            break

                    vpn_key = protocols.awg_config_to_vpn_key(cfg, srv_ip, port)
                    return JSONResponse({"key": vpn_key, "type": "vpn", "name": name})

                elif ctype == "multi":
                    # Для multi: берём AWG часть и конвертируем в vpn://
                    multi_data = json.loads(cfg) if isinstance(cfg, str) else cfg
                    awg_cfg = multi_data.get("amneziawg", "")
                    if awg_cfg:
                        with open(settings.server_endpoint) as f:
                            ep = f.read().strip()
                        srv_ip = ep.split(":")[0] if ":" in ep else ep

                        port = 51820
                        for line in awg_cfg.split("\n"):
                            if line.strip().startswith("Endpoint"):
                                ep_val = line.split("=", 1)[1].strip()
                                if ":" in ep_val:
                                    port = int(ep_val.rsplit(":", 1)[1])
                                break

                        vpn_key = protocols.awg_config_to_vpn_key(awg_cfg, srv_ip, port)
                        return JSONResponse(
                            {"key": vpn_key, "type": "vpn", "name": name}
                        )
                    else:
                        # Fallback: hysteria URI
                        hy_cfg = multi_data.get("hysteria", "")
                        return JSONResponse(
                            {"key": hy_cfg, "type": "hy2", "name": name}
                        )

                elif ctype == "hysteria":
                    # Hysteria уже имеет hy2:// формат
                    return JSONResponse({"key": cfg, "type": "hy2", "name": name})

                else:
                    return JSONResponse(
                        {"error": f"unsupported type: {ctype}"}, status_code=400
                    )

            except Exception as e:
                logger.error(
                    f"[VPN-KEY] Error generating key for client {client_id}: {e}"
                )
                return JSONResponse({"error": str(e)}, status_code=500)
