from app.routers.shared import (
    Request,
    StarletteResponse,
    db,
    logger,
    usage_tracker,
)


def register(app):
    @app.get("/api/clients/stats")
    async def get_clients_stats(r: Request):
        """API для получения статистики клиентов в реальном времени (polling)"""
        if not db.check_auth(r):
            return StarletteResponse(b"unauthorized", status_code=401)

        try:
            usage_by_id = await usage_tracker.current()
        except Exception as exc:
            logger.warning("[USAGE] polling state unavailable: %s", exc)
            try:
                usage_by_id = await usage_tracker.totals()
            except Exception as totals_exc:
                logger.error(
                    "[USAGE] stored polling totals unavailable: %s", totals_exc
                )
                usage_by_id = {}

        result = {}
        active_count = 0
        for client_id, stats in usage_by_id.items():
            online = bool(stats.get("online", False))
            active_count += int(online)
            last_seen = stats.get("last_handshake", "never")
            if last_seen == "never" and stats.get("last_seen_at"):
                last_seen = stats["last_seen_at"].strftime("%Y-%m-%d %H:%M:%S")
            result[str(client_id)] = {
                "active": online,
                "rx": stats.get("rx", "0 B"),
                "tx": stats.get("tx", "0 B"),
                "last_seen": last_seen,
                "ip": stats.get("last_ip", ""),
            }

        return {
            "clients": result,
            "active_count": active_count,
            "total_count": len(result),
        }

    @app.get("/api/clients/{client_id}/ip-history")
    async def get_client_ip_history(client_id: int, r: Request):
        """Return persistent public-IP history for a client."""
        if not db.check_auth(r):
            return StarletteResponse(b"unauthorized", status_code=401)
        return {
            "client_id": client_id,
            "history": await usage_tracker.ip_history(client_id),
        }
