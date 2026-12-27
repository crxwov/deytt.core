"""Ежемесячная квота AmneziaWG: выдача ключа при активации и принуждение.

Официальный WireGuard не умеет ограничивать число устройств или трафик,
поэтому модель такая же, как у прокси-планов: одна квота (по умолчанию
100 ГБ / 30 дней) на пользователя. Учитывает суммарный трафик по всем его
активным AWG-клиентам; при перерасходе или истечении окна все ключи
пользователя удаляются с интерфейса и деактивируются — подключиться
заново уже нельзя до следующей оплаты.

Учёт дельтами (`awg_plans.used_bytes`/`last_sum`), а не «сейчас минус база»:
`total_octets` — накопленный счётчик на клиента, и при перевыпуске/сбросе
ключа старый ряд исчезает, уменьшая сумму. Вычитаем только рост, поэтому
сброс ключа не обнуляет израсходованную квоту.
"""

from __future__ import annotations

import logging
import math
import secrets
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.protocols import protocols

logger = logging.getLogger(__name__)

AWG_TYPES = ("wireguard", "wireguard31", "amnezia_isolated")
# Пиры могут жить на любом из четырёх интерфейсов (awg0 стандарт, awg1
# профили, awg2 изолированный, awg3 beta) — отзыв квоты обязан снимать их все.
# квоты обязан делать так же, иначе изолированный ключ переживёт перерасход.
AWG_ALL_PORTS = (51820, 51821, 51822, 51823)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def _clients_sum(d, tg_id: int) -> int:
    """Сумма накопленного трафика по всем активным AWG-клиентам пользователя.

    client_traffic_counters хранит rx/tx-итоги на пару (client, source), а
    источники AWG помечены 'awg:{iface}' — берём только их, не смешивая с
    прочими протоколами того же клиента.
    """
    placeholders = ", ".join("?" for _ in AWG_TYPES)
    row = await (await d.execute(
        "SELECT COALESCE(SUM(c.rx_total_bytes + c.tx_total_bytes), 0) "
        "FROM client_traffic_counters c "
        "JOIN clients cl ON cl.id = c.client_id "
        "WHERE cl.tg_id=? AND c.source_id LIKE 'awg:%' "
        f"AND cl.type IN ({placeholders}) AND cl.is_active=1",
        (int(tg_id), *AWG_TYPES),
    )).fetchone()
    return int(row[0] or 0)


async def _create_awg_client(d, tg_id: int) -> dict:
    """Создать AWG-клиента с резервированием IP в БД до добавления пира."""
    from app._protocols.awg import awg_ip_allocation_lock
    from app.protocols_shared import STANDARD_AWG_ENDPOINT_HOST, STANDARD_AWG_PORT

    name = f"awg_{int(tg_id)}_{secrets.token_hex(3)}"
    ts = _now().strftime("%Y-%m-%d %H:%M:%S")
    async with awg_ip_allocation_lock(d, STANDARD_AWG_PORT):
        cfg, pub, ip = await protocols.generate_amneziawg(name, d)
        await d.execute(
            "INSERT INTO clients (name, type, config, client_pubkey, ip_address, "
            "created_at, first_seen, is_active, tg_id) "
            "VALUES (?, 'wireguard', ?, ?, ?, ?, ?, 1, ?)",
            (name, cfg, pub, ip, ts, ts, int(tg_id)),
        )
        await d.commit()

    peer_added = False
    try:
        peer_added = bool(await protocols.add_awg_peer(pub, ip))
        if not peer_added:
            raise RuntimeError("не удалось добавить пира AmneziaWG")
    except Exception:
        await d.execute("UPDATE clients SET is_active=0 WHERE name=?", (name,))
        await d.commit()
        if peer_added:
            try:
                await protocols.remove_awg_peer(pub, port=STANDARD_AWG_PORT)
            except Exception as cleanup_exc:
                logger.critical(
                    "[AWG-QUOTA] failed to rollback orphan peer %s: %s",
                    pub[:8], cleanup_exc,
                )
        raise
    vpn_key = protocols.awg_config_to_vpn_key(cfg, STANDARD_AWG_ENDPOINT_HOST, STANDARD_AWG_PORT)
    return {"name": name, "config": cfg, "vpn_key": vpn_key}


async def issue_awg_plan(db, *, tg_id: int, quota_bytes: int | None = None,
                         months: int | None = 1, unlimited_traffic: bool = False,
                         unlimited_time: bool = False) -> dict:
    """Выдать (или продлить) AWG-план; при новой выдаче — создать ключ.

    Идемпотентна к повторным оплатам: активный план продлевается на 30 дней
    за месяц и квота пополняется. Нулевой лимит означает безлимитный трафик;
    ``unlimited_time`` оставляет срок действия открытым. Ключ создаётся только
    если его нет (все активные AWG-клиенты пользователя считаются его ключами).
    """
    if not 1 <= int(tg_id) < 2 ** 63:
        raise ValueError("некорректный tg_id")
    if unlimited_traffic:
        quota_bytes = 0
    else:
        quota_bytes = int(
            quota_bytes if quota_bytes is not None
            else settings.awg_plan_default_gb * (2 ** 30)
        )
        if quota_bytes <= 0:
            raise ValueError("квота должна быть положительной")
    if not unlimited_time and (months is None or not 1 <= int(months) <= 36):
        raise ValueError("срок: 1–36 месяцев")

    now = _now()
    duration = timedelta(days=30 * int(months)) if not unlimited_time else None
    async with db.connect() as d:
        existing = await (await d.execute(
            "SELECT id, quota_bytes, expires_at FROM awg_plans "
            "WHERE tg_id=? AND status='active' ORDER BY id DESC",
            (int(tg_id),),
        )).fetchone()
        extended = existing is not None
        if extended:
            plan_id = int(existing[0])
            previous_quota = int(existing[1])
            total_quota = (
                0 if unlimited_traffic or previous_quota == 0
                else previous_quota + quota_bytes
            )
            expires_at = (
                None if unlimited_time or existing[2] is None
                else max(existing[2], now) + duration
            )
            await d.execute(
                "UPDATE awg_plans SET quota_bytes=?, expires_at=?, updated_at=NOW() WHERE id=?",
                (total_quota, expires_at, plan_id),
            )
            active = await (await d.execute(
                "SELECT id FROM clients WHERE tg_id=? AND is_active=1 "
                "AND type IN ('wireguard','wireguard31','amnezia_isolated')",
                (int(tg_id),),
            )).fetchone()
            key = None if active else await _create_awg_client(d, int(tg_id))
        else:
            expires_at = None if unlimited_time else now + duration
            total_quota = quota_bytes
            plan_row = await (await d.execute(
                "INSERT INTO awg_plans (tg_id, quota_bytes, last_sum, expires_at) "
                "VALUES (?, ?, ?, ?) RETURNING id",
                (int(tg_id), total_quota, await _clients_sum(d, int(tg_id)), expires_at),
            )).fetchone()
            plan_id = int(plan_row[0])
            active = await (await d.execute(
                "SELECT id FROM clients WHERE tg_id=? AND is_active=1 "
                "AND type IN ('wireguard','wireguard31','amnezia_isolated')",
                (int(tg_id),),
            )).fetchone()
            key = None if active else await _create_awg_client(d, int(tg_id))
        await d.commit()

    logger.warning("[AWG-QUOTA] %s plan=%s tg_id=%s by=issue",
                   "extended" if extended else "issued", plan_id, tg_id)
    return {
        "plan_id": plan_id, "tg_id": int(tg_id), "extended": extended,
        "quota_bytes": total_quota,
        "expires_at": expires_at.isoformat(sep=" ") if expires_at else None, "key": key,
    }


def _extract_awg_endpoint(config: str) -> tuple[str, int] | None:
    """Return ``(host, port)`` from an AmneziaWG client config ``Endpoint`` line."""
    for raw_line in str(config or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";", "[")) or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip().lower() != "endpoint":
            continue
        endpoint = value.strip()
        if ":" not in endpoint:
            return None
        host, raw_port = endpoint.rsplit(":", 1)
        host = host.strip().strip("[]")
        try:
            port = int(raw_port.strip())
        except ValueError:
            return None
        if host and 1 <= port <= 65535:
            return host, port
    return None


async def revoke_awg_plan(db, plan_id: int, *, reason: str = "",
                          remove_clients: bool = True) -> dict:
    """Отозвать план: снять пиеров с интерфейса и деактивировать клиентов."""
    async with db.connect() as d:
        async with d.transaction():
            plan = await (await d.execute(
                "SELECT tg_id FROM awg_plans WHERE id=? AND status='active'", (plan_id,),
            )).fetchone()
            if not plan:
                return {"plan_id": plan_id, "removed": 0, "skipped": True}
            tg_id = int(plan[0])
            rows = []
            if remove_clients:
                rows = await (await d.execute(
                    "SELECT id, client_pubkey, config FROM clients "
                    "WHERE tg_id=? AND is_active=1 "
                    "AND type IN ('wireguard','wireguard31','amnezia_isolated')",
                    (tg_id,),
                )).fetchall()

            failed_clients: list[int] = []
            for client_id, pubkey, config in ((int(r[0]), r[1], r[2] if len(r) > 2 else "") for r in rows):
                if pubkey:
                    endpoint = _extract_awg_endpoint(config or "")
                    remote_match = (
                        protocols._find_remote_awg_server(endpoint[0], endpoint[1])
                        if endpoint and hasattr(protocols, "_find_remote_awg_server")
                        else None
                    )
                    if remote_match is not None and endpoint is not None:
                        try:
                            removed_from_all = bool(
                                await protocols.remove_awg_peer(
                                    pubkey, port=endpoint[1], host=endpoint[0]
                                )
                            )
                        except Exception as exc:  # noqa: BLE001
                            removed_from_all = False
                            logger.warning(
                                "[AWG-QUOTA] remote peer remove failed %s@%s:%s: %s",
                                pubkey[:8], endpoint[0], endpoint[1], exc,
                            )
                    else:
                        removed_from_all = True
                        for port in AWG_ALL_PORTS:
                            try:
                                removed = await protocols.remove_awg_peer(pubkey, port=port)
                            except Exception as exc:  # noqa: BLE001
                                removed = False
                                logger.warning("[AWG-QUOTA] peer remove failed %s@%s: %s",
                                               pubkey[:8], port, exc)
                            removed_from_all = bool(removed) and removed_from_all
                    if not removed_from_all:
                        failed_clients.append(client_id)

            if failed_clients:
                raise RuntimeError(
                    "не удалось удалить AWG-пиры: "
                    + ",".join(str(client_id) for client_id in failed_clients)
                )

            for client_id, _pubkey, _cfg in ((int(r[0]), r[1], r[2] if len(r) > 2 else "") for r in rows):
                await d.execute(
                    "UPDATE clients SET is_active=0 WHERE id=?", (client_id,),
                )
            await d.execute(
                "UPDATE awg_plans SET status='revoked', revoked_at=NOW(), "
                "note=?, updated_at=NOW() WHERE id=?", (reason[:255], plan_id),
            )
    removed = len(rows)
    logger.warning("[AWG-QUOTA] plan=%s tg_id=%s revoked (%s), clients removed=%s",
                   plan_id, tg_id, reason or "вручную", removed)
    return {"plan_id": plan_id, "tg_id": tg_id, "removed": removed}


async def awg_plan_status(db, tg_id: int) -> dict | None:
    async with db.connect() as d:
        row = await (await d.execute(
            "SELECT id, quota_bytes, used_bytes, expires_at FROM awg_plans "
            "WHERE tg_id=? AND status='active' ORDER BY id DESC",
            (int(tg_id),),
        )).fetchone()
        if not row:
            return None
        # used_bytes обновляется циклом трекера; для показа прибавим прирост
        # с последнего снятия, чтобы экран не отставал на интервал снятия.
        live = await _clients_sum(d, int(tg_id))
        delta = max(0, live - await _last_sum(d, int(row[0])))
        used = int(row[2] or 0) + delta
        keys = await (await d.execute(
            "SELECT name, ip_address FROM clients "
            "WHERE tg_id=? AND is_active=1 "
            "AND type IN ('wireguard','wireguard31','amnezia_isolated') "
            "ORDER BY id", (int(tg_id),),
        )).fetchall()
    return {
        "plan_id": int(row[0]),
        "quota_bytes": int(row[1]), "used_bytes": used,
        "expires_at": row[3].isoformat(sep=" ") if row[3] else None,
        "days_left": max(0, math.ceil((row[3] - _now()).total_seconds() / 86400)) if row[3] else None,
        "keys": [{"name": k[0], "ip": k[1]} for k in keys],
    }


async def _last_sum(d, plan_id: int) -> int:
    row = await (await d.execute(
        "SELECT last_sum FROM awg_plans WHERE id=?", (plan_id,),
    )).fetchone()
    return int(row[0] or 0) if row else 0


async def enforce_awg_plans(db) -> list[dict]:
    """Накопить дельты трафика и отозвать перерасход/просрочку. Зовётся из трекера."""
    actions: list[dict] = []
    async with db.connect() as d:
        plans = await (await d.execute(
            "SELECT id, tg_id, quota_bytes, used_bytes, last_sum, expires_at "
            "FROM awg_plans WHERE status='active'",
            (),
        )).fetchall()
        to_revoke = []
        for row in plans:
            plan_id, tg_id = int(row[0]), int(row[1])
            quota, used, last_sum = int(row[2]), int(row[3] or 0), int(row[4] or 0)
            expires_at = row[5]
            live = await _clients_sum(d, tg_id)
            delta = live - last_sum
            if delta > 0:
                used += delta
            # при падении суммы (ключи удалены/перевыпущены) last_sum
            # догоняем вниз, но used остаётся накопленным — квота не обнуляется
            new_last = max(live, 0)
            await d.execute(
                "UPDATE awg_plans SET used_bytes=?, last_sum=?, updated_at=NOW() WHERE id=?",
                (used, new_last, plan_id),
            )
            if quota > 0 and used >= quota:
                to_revoke.append((plan_id, "квота AmneziaWG исчерпана"))
            elif expires_at and expires_at < _now():
                to_revoke.append((plan_id, "срок AmneziaWG истёк"))
        await d.commit()
    for plan_id, reason in to_revoke:
        await revoke_awg_plan(db, plan_id, reason=reason)
        actions.append({"plan_id": plan_id, "reason": reason})
    return actions
