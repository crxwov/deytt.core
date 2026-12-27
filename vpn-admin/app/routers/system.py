"""Route group extracted from the legacy admin router: system."""

from .shared import (
    JSONResponse,
    Request,
    _admin_api_guard,
    db,
    logger,
    protocols,
    re,
    trigger_xray_sync,
)


def register(app):
    @app.get("/api/system/stats")
    async def system_stats(r: Request):
        """API: системная статистика сервера (CPU, RAM, Disk)"""
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error


        stats = {}
        try:
            # CPU usage
            cpu_out = await protocols._run_cmd("top", "-bn1")
            for line in cpu_out.splitlines():
                if "Cpu(s)" in line or "%Cpu" in line:
                    idle = re.search(r'(\d+\.?\d*)\s*(?:id|%?\s*id)', line)
                    if idle:
                        stats["cpu_percent"] = round(100 - float(idle.group(1)), 1)
                    break

            # RAM usage
            mem_out = await protocols._run_cmd("free", "-m")
            for line in mem_out.splitlines():
                if line.startswith("Mem:"):
                    parts = line.split()
                    total = int(parts[1])
                    used = int(parts[2])
                    stats["ram_used_mb"] = used
                    stats["ram_total_mb"] = total
                    stats["ram_percent"] = round(used / total * 100, 1) if total > 0 else 0
                    break

            # Disk usage
            disk_out = await protocols._run_cmd("df", "-h", "/")
            lines = disk_out.strip().splitlines()
            if len(lines) >= 2:
                parts = lines[1].split()
                stats["disk_used"] = parts[2] if len(parts) > 2 else "N/A"
                stats["disk_total"] = parts[1] if len(parts) > 1 else "N/A"
                stats["disk_percent"] = parts[4] if len(parts) > 4 else "N/A"

            # Uptime
            uptime_out = await protocols._run_cmd("uptime", "-p")
            stats["uptime"] = uptime_out.strip()

            # Load average
            load_out = await protocols._run_cmd("cat", "/proc/loadavg")
            parts = load_out.strip().split()
            if len(parts) >= 3:
                stats["load_1"] = parts[0]
                stats["load_5"] = parts[1]
                stats["load_15"] = parts[2]

        except Exception as e:
            logger.error(f"[SYSTEM] Error getting stats: {e}")
            stats["error"] = "failed to load system stats"

        return JSONResponse(stats)

    # ============================================
    # Массовые операции с клиентами
    # ============================================

    @app.post("/api/clients/mass-delete")
    async def mass_delete_clients(r: Request):
        """API: массовое удаление клиентов по критерию"""
        _, error = _admin_api_guard(r)
        if error:
            return error

        try:
            body = await r.json()
            criterion = body.get("criterion", "")  # "inactive", "all_hysteria", "all_wireguard"

            if not criterion:
                return JSONResponse({"error": "No criterion specified"}, status_code=400)

            async with db.connect() as d:
                deleted = 0

                if criterion == "inactive":
                    # Удалить всех неактивных клиентов
                    rows = await (await d.execute(
                        "SELECT id, client_pubkey, type FROM clients WHERE is_active=0"
                    )).fetchall()

                elif criterion == "offline_long":
                    # Удалить только не использовавшиеся ключи старше семи дней.
                    rows = await (await d.execute(
                        "SELECT id, client_pubkey, type FROM clients "
                        "WHERE is_active=1 AND first_seen='never' "
                        "AND created_at < NOW() - INTERVAL '7 days'"
                    )).fetchall()

                else:
                    return JSONResponse({"error": f"Unknown criterion: {criterion}"}, status_code=400)

                for client_id, pubkey, client_type in rows:
                    if client_type in ("wireguard", "wireguard31", "multi") and pubkey:
                        peer_removed = False
                        for port in (51820, 51821, 51822, 51823):
                            try:
                                peer_removed = await protocols.remove_awg_peer(pubkey.strip(), port=port) or peer_removed
                            except Exception as exc:
                                logger.warning(
                                    "[MASS DELETE] Peer removal failed for client=%d port=%d: %s",
                                    client_id,
                                    port,
                                    exc,
                                )
                        if not peer_removed:
                            logger.warning("[MASS DELETE] No AWG peer removed for client=%d", client_id)
                    await d.execute("DELETE FROM clients WHERE id=?", (client_id,))
                    deleted += 1

                await d.commit()
                trigger_xray_sync()
                logger.info(f"[MASS DELETE] Deleted {deleted} clients by criterion '{criterion}'")
                return JSONResponse({"message": f"Deleted {deleted} clients", "count": deleted})

        except Exception as e:
            logger.error(f"[MASS DELETE] Error: {e}")
            return JSONResponse({"error": "Internal server error"}, status_code=500)
