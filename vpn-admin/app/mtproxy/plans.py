"""Планы квот трафика Telegram-прокси: выдача, продление, отзыв, контроль."""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from app.config import settings

from .config import build_proxy_link, generate_proxy_name, generate_secret
from .servers import _list_enabled_servers, sync_server_in_transaction

logger = logging.getLogger(__name__)

# ── планы: общая квота трафика пользователя по всем узлам ─────────────────────
#
# Один план = одно окно квоты (напр. 100 ГБ / 30 дней) для пользователя. При
# выдаче на каждом готовом узле создаётся отдельный ключ (уникальный секрет),
# все ключи связаны plan_id. Движок умеет резать только по своему счётчику на
# узле, поэтому общая квота обеспечивается мониторингом: сумма накопленного
# трафика по всем ключам плана сравнивается с quota_bytes, при превышении все
# ключи плана отзываются. Квота привязана к пользователю (не к ключу) — сброс
# ключа не обнуляет расход.

PROXY_GB = 2 ** 30


async def _plan_used_bytes_raw(d, plan_id: int) -> int:
    row = await (await d.execute(
        "SELECT COALESCE(SUM(c.total_octets), 0) FROM tg_proxies p "
        "JOIN tg_proxy_counters c ON c.proxy_id = p.id "
        "WHERE p.plan_id=? AND p.status='active'",
        (plan_id,),
    )).fetchone()
    return int(row[0] or 0)


async def _plan_used_bytes(d, plan_id: int) -> int:
    raw = await _plan_used_bytes_raw(d, plan_id)
    row = await (await d.execute(
        "SELECT quota_exempt_bytes FROM proxy_plans WHERE id=?", (plan_id,)
    )).fetchone()
    return max(0, raw - int(row[0] or 0)) if row else raw


async def issue_plan(db, *, tg_id: int, quota_bytes: int, months: int,
                     days: int | None = None, unlimited_traffic: bool = False,
                     unlimited_time: bool = False,
                     per_key_conns: int | None = None, note: str = "",
                     server_ids: Iterable[int] | None = None) -> dict[str, Any]:
    """Создать план и по ключу на каждый готовый узел; вернуть план и ссылки.

    Идемпотентна к продлению: если у tg_id уже есть активный план, он
    продлевается (окно +30 дней за месяц, квота пополняется), а на узлах,
    где ключей плана ещё нет (например узел добавили позже), ключи добираются.
    Бот может звать это повторно после оплаты — дублей не будет.
    """
    if not (1 <= int(tg_id) < 2 ** 63):
        raise ValueError("некорректный tg_id")
    if unlimited_traffic:
        quota_bytes = 0
    elif quota_bytes <= 0:
        raise ValueError("квота должна быть положительной")
    if days is not None and unlimited_time:
        raise ValueError("нельзя задать и бессрочный план, и срок в днях")
    if days is not None:
        if not 1 <= int(days) <= 365:
            raise ValueError("срок: 1–365 дней")
        duration = timedelta(days=int(days))
    elif unlimited_time:
        duration = None
    else:
        if not 1 <= int(months) <= 36:
            raise ValueError("срок: 1–36 месяцев")
        duration = timedelta(days=30 * int(months))
    conns = int(per_key_conns or settings.mtproxy_default_max_conns)
    if not 1 <= conns <= 512:
        raise ValueError("лимит подключений: 1–512")

    allowed = {int(s) for s in server_ids} if server_ids else None
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    sync_targets: set[int] = set()
    warnings: list[str] = []
    async with db.connect() as d:
        async with d.transaction():
            servers = await _list_enabled_servers(d)
            ready = [
                s for s in servers
                if s["mtproxy_installed_at"]
                and (allowed is None or int(s["id"]) in allowed)
            ]
            if not ready:
                raise RuntimeError("нет ни одного установленного узла для прокси")

            self_grant = note.strip().lower() == "self"
            if self_grant:
                # Serialize the historical claim check across bot and Mini App
                # requests; otherwise two transactions can both observe no plan.
                user_row = await (await d.execute(
                    "SELECT access_type, subscription_expires_at, blocked_at FROM tg_users "
                    "WHERE tg_id=? FOR UPDATE",
                    (int(tg_id),),
                )).fetchone()
                if (
                    not user_row
                    or user_row[2] is not None
                    or user_row[0] not in ("premium", "trial")
                    or (user_row[1] is not None and user_row[1] <= now)
                ):
                    raise RuntimeError("бесплатная выдача прокси доступна только для активной подписки")
                if user_row[0] == "trial" and user_row[1] is not None and duration is not None:
                    duration = min(duration, max(timedelta(days=1), user_row[1] - now))

            existing = await (await d.execute(
                "SELECT id, quota_bytes, expires_at, per_key_conns, self_grant_claimed_at, "
                "trial_unlimited_until, trial_base_quota_bytes, quota_exempt_bytes, "
                "trial_base_used_bytes FROM proxy_plans "
                "WHERE tg_id=? AND status='active' ORDER BY id DESC",
                (int(tg_id),),
            )).fetchone()
            extended = existing is not None
            if self_grant:
                if extended:
                    raise RuntimeError("бесплатная выдача прокси уже использована")
                claimed_before = await (await d.execute(
                    "SELECT 1 FROM proxy_plans WHERE tg_id=? AND self_grant_claimed_at IS NOT NULL LIMIT 1",
                    (int(tg_id),),
                )).fetchone()
                if claimed_before:
                    raise RuntimeError("бесплатная выдача прокси уже использована")
            trial_until = None
            trial_base_quota = None
            trial_base_used = None
            if extended:
                plan_id = int(existing[0])
                current_trial = existing[5] and existing[5] > now
                if unlimited_time:
                    expires_at = None
                    trial_until = trial_base_quota = trial_base_used = None
                    total_quota = (
                        0 if unlimited_traffic or int(existing[1]) == 0
                        else int(existing[1]) + int(quota_bytes)
                    )
                elif days is not None and unlimited_traffic:
                    expires_at = max(existing[2] or now, now + duration)
                    trial_until = now + duration
                    trial_base_quota = (
                        int(existing[6]) if existing[6] is not None else
                        (int(existing[1]) if int(existing[1]) > 0 else None)
                    )
                    trial_base_used = (
                        int(existing[8]) if current_trial and existing[8] is not None
                        else await _plan_used_bytes(d, plan_id)
                    )
                    total_quota = 0
                else:
                    expires_at = max(existing[2] or now, now) + duration
                    if current_trial and not unlimited_traffic:
                        trial_until = existing[5]
                        prior_base = int(existing[6] or 0)
                        trial_base_quota = prior_base + int(quota_bytes)
                        trial_base_used = existing[8]
                        total_quota = 0
                    elif unlimited_traffic:
                        total_quota = 0
                    else:
                        total_quota = 0 if int(existing[1]) == 0 else int(existing[1]) + int(quota_bytes)
                conns = int(existing[3]) or conns
                await d.execute(
                    "UPDATE proxy_plans SET quota_bytes=?, expires_at=?, per_key_conns=?, "
                    "trial_unlimited_until=?, trial_base_quota_bytes=?, trial_base_used_bytes=?, "
                    "note=?, updated_at=NOW() WHERE id=?",
                    (total_quota, expires_at, conns, trial_until, trial_base_quota, trial_base_used,
                     note[:255] or "продлён", plan_id),
                )
                # старые ключи плана живут до нового срока — иначе продление
                # посреди окна оставило бы часть узлов с коротким expires
                await d.execute(
                    "UPDATE tg_proxies SET expires_at=?, quota_bytes=?, updated_at=NOW() "
                    "WHERE plan_id=? AND status='active'",
                    (expires_at, total_quota, plan_id),
                )
                have = {
                    int(r[0]) for r in await (await d.execute(
                        "SELECT DISTINCT server_id FROM tg_proxies "
                        "WHERE plan_id=? AND status='active'",
                        (plan_id,),
                    )).fetchall()
                }
                targets = [s for s in ready if int(s["id"]) not in have]
            else:
                expires_at = None if unlimited_time else now + duration
                total_quota = int(quota_bytes)
                plan_row = await (await d.execute(
                    "INSERT INTO proxy_plans (tg_id, quota_bytes, per_key_conns, expires_at, note, "
                    "trial_unlimited_until, trial_base_quota_bytes, trial_base_used_bytes, "
                    "self_grant_claimed_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, CASE WHEN ?='self' THEN NOW() ELSE NULL END) RETURNING id",
                    (int(tg_id), total_quota, conns, expires_at, note[:255],
                     expires_at if days is not None and unlimited_traffic else None,
                     note.strip().lower()),
                )).fetchone()
                plan_id = int(plan_row[0])
                targets = ready

            keys: list[dict[str, Any]] = []
            for server in targets:
                name = generate_proxy_name(tg_id)
                secret = generate_secret()
                tls_domain = str(server.get("mtproxy_tls_domain") or settings.mtproxy_default_tls_domain or "")
                mode = "tls" if tls_domain else "secure"
                endpoint = str(server["mtproxy_endpoint"])
                port = int(server["mtproxy_port"])
                await d.execute(
                    "INSERT INTO tg_proxies (tg_id, name, server_id, endpoint, port, secret_hex, "
                    "tls_domain, mode, max_conns, quota_bytes, expires_at, status, note, plan_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)",
                    (int(tg_id), name, int(server["id"]), endpoint, port, secret,
                     tls_domain, mode, conns, total_quota, expires_at,
                     f"план #{plan_id}", plan_id),
                )
                keys.append({
                    "server_id": int(server["id"]), "name": name,
                    "endpoint": endpoint, "port": port, "mode": mode,
                    "link": build_proxy_link(endpoint, port, mode, secret, tls_domain),
                    "link_tme": build_proxy_link(endpoint, port, mode, secret, tls_domain, tme=True),
                })
            key_count = await (await d.execute(
                "SELECT COUNT(*) FROM tg_proxies WHERE plan_id=? AND status='active'", (plan_id,)
            )).fetchone()
            per_key_quota = (
                0 if total_quota == 0
                else max(1, math.ceil(total_quota / max(1, int(key_count[0]))))
            )
            await d.execute(
                "UPDATE tg_proxies SET quota_bytes=?, updated_at=NOW() "
                "WHERE plan_id=? AND status='active'", (per_key_quota, plan_id)
            )
            rows = await (await d.execute(
                "SELECT DISTINCT server_id FROM tg_proxies WHERE plan_id=? AND status='active'",
                (plan_id,),
            )).fetchall()
            sync_targets = {int(row[0]) for row in rows if row[0] is not None}
            successful_syncs: set[int] = set()
            for server_id in sorted(sync_targets):
                try:
                    await sync_server_in_transaction(d, server_id)
                    successful_syncs.add(server_id)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "[MTPROXY] issue sync failed server_id=%s: %s", server_id, exc
                    )
                    warnings.append(f"узел {server_id}: {exc}")
                    # Удаляем ключ недоступного/сбойного узла, чтобы клиенту не отдавалась битая ссылка
                    await d.execute(
                        "DELETE FROM tg_proxies WHERE plan_id=? AND server_id=?",
                        (plan_id, server_id),
                    )
            keys = [k for k in keys if k["server_id"] in successful_syncs]
            if not successful_syncs:
                raise RuntimeError("не удалось применить конфигурацию ни на одном узле")
            # Пересчитываем квоту на ключ среди реально применившихся узлов
            if total_quota > 0 and keys:
                per_key_quota = max(1, math.ceil(total_quota / len(keys)))
                await d.execute(
                    "UPDATE tg_proxies SET quota_bytes=?, updated_at=NOW() "
                    "WHERE plan_id=? AND status='active'", (per_key_quota, plan_id)
                )
    logger.warning("[MTPROXY] %s plan=%s tg_id=%s new_keys=%s by=issue_plan",
                   "extended" if extended else "issued", plan_id, tg_id, len(keys))
    return {
        "plan_id": plan_id, "tg_id": int(tg_id), "extended": extended,
        "quota_bytes": total_quota, "months": int(months),
        # строка, а не datetime: hand-off в JSONResponse без общего энкодера
        "expires_at": expires_at.isoformat(sep=" ") if expires_at else None,
        "keys": keys, "warnings": warnings,
    }


async def revoke_plan(db, plan_id: int, *, reason: str = "") -> dict[str, Any]:
    """Отозвать план и все его активные ключи, пересинхронизировать узлы."""
    affected: set[int] = set()
    async with db.connect() as d:
        async with d.transaction():
            rows = await (await d.execute(
                "SELECT server_id FROM tg_proxies WHERE plan_id=? AND status='active'",
                (plan_id,),
            )).fetchall()
            affected = {int(r[0]) for r in rows if r[0] is not None}
            used = await _plan_used_bytes(d, plan_id)
            await d.execute(
                "UPDATE tg_proxies SET status='revoked', revoked_at=NOW(), updated_at=NOW() "
                "WHERE plan_id=? AND status='active'", (plan_id,),
            )
            await d.execute(
                "UPDATE proxy_plans SET status='revoked', revoked_at=NOW(), used_bytes=?, "
                "note=CASE WHEN note='' THEN ? ELSE note END, updated_at=NOW() "
                "WHERE id=? AND status='active'",
                (int(used), reason[:255], plan_id),
            )
            successful_syncs: set[int] = set()
            for server_id in sorted(affected):
                try:
                    await sync_server_in_transaction(d, server_id)
                    successful_syncs.add(server_id)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "[MTPROXY] revoke sync failed server_id=%s: %s", server_id, exc
                    )
    return {"plan_id": plan_id, "revoked_servers": sorted(successful_syncs)}


async def plan_status(db, tg_id: int) -> dict[str, Any] | None:
    """Активный план пользователя: квота, расход, узлы со ссылками."""
    async with db.connect() as d:
        plan = await (await d.execute(
            "SELECT id, quota_bytes, used_bytes, per_key_conns, expires_at, created_at "
            "FROM proxy_plans WHERE tg_id=? AND status='active' ORDER BY id DESC",
            (int(tg_id),),
        )).fetchall()
        if not plan:
            return None
        row = plan[0]
        plan_id = int(row[0])
        used = await _plan_used_bytes(d, plan_id)
        key_rows = await (await d.execute(
            "SELECT p.name, p.endpoint, p.port, p.mode, p.secret_hex, COALESCE(p.tls_domain,''), "
            "p.curr_connects, COALESCE(c.total_octets, 0), COALESCE(s.name, s.region, s.host) "
            "FROM tg_proxies p LEFT JOIN tg_proxy_counters c ON c.proxy_id=p.id "
            "LEFT JOIN servers s ON s.id=p.server_id "
            "WHERE p.plan_id=? AND p.status='active' ORDER BY p.id",
            (plan_id,),
        )).fetchall()
    servers_view = []
    for k in key_rows:
        servers_view.append({
            "name": k[0], "endpoint": k[1], "port": int(k[2]), "mode": k[3],
            "link": build_proxy_link(k[1], int(k[2]), k[3], k[4], k[5]),
            "curr_connects": int(k[6] or 0), "used_bytes": int(k[7] or 0),
            "server_name": k[8],
        })
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    # SELECT: id, quota_bytes, used_bytes, per_key_conns, expires_at, created_at
    expires_at = row[4]
    return {
        "plan_id": plan_id,
        "quota_bytes": int(row[1]), "used_bytes": used,
        "per_key_conns": int(row[3]),
        "expires_at": expires_at.isoformat(sep=" ") if expires_at else None,
        "days_left": max(0, math.ceil((expires_at - now).total_seconds() / 86400)) if expires_at else None,
        "keys": servers_view,
    }


async def enforce_plans(db) -> list[dict[str, Any]]:
    """Обновить used_bytes активных планов и отозвать перерасход/просрочку."""
    actions: list[dict[str, Any]] = []
    async with db.connect() as d:
        plans = await (await d.execute(
            "SELECT id, quota_bytes, expires_at, trial_unlimited_until, trial_base_quota_bytes, "
            "trial_base_used_bytes "
            "FROM proxy_plans WHERE status='active'",
            (),
        )).fetchall()
        overdue = []
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for p in plans:
            plan_id, quota_bytes, expires_at = int(p[0]), int(p[1]), p[2]
            trial_until, trial_base, trial_base_used = p[3], p[4], p[5]
            if trial_until and trial_until <= now and trial_base is not None:
                async with d.transaction():
                    key_count = await (await d.execute(
                        "SELECT COUNT(*) FROM tg_proxies WHERE plan_id=? AND status='active'",
                        (plan_id,),
                    )).fetchone()
                    restored_quota = max(1, math.ceil(int(trial_base) / max(1, int(key_count[0]))))
                    raw_used = await _plan_used_bytes_raw(d, plan_id)
                    restored_exempt = max(0, raw_used - int(trial_base_used or 0))
                    await d.execute(
                        "UPDATE proxy_plans SET quota_bytes=?, trial_unlimited_until=NULL, "
                        "trial_base_quota_bytes=NULL, trial_base_used_bytes=NULL, "
                        "quota_exempt_bytes=?, updated_at=NOW() WHERE id=?",
                        (int(trial_base), restored_exempt, plan_id),
                    )
                    await d.execute(
                        "UPDATE tg_proxies SET quota_bytes=?, updated_at=NOW() "
                        "WHERE plan_id=? AND status='active'", (restored_quota, plan_id),
                    )
                    servers = await (await d.execute(
                        "SELECT DISTINCT server_id FROM tg_proxies WHERE plan_id=? AND status='active'",
                        (plan_id,),
                    )).fetchall()
                    for server in servers:
                        if server[0] is not None:
                            await sync_server_in_transaction(d, int(server[0]))
                quota_bytes = int(trial_base)
            used = await _plan_used_bytes(d, plan_id)
            await d.execute(
                "UPDATE proxy_plans SET used_bytes=?, updated_at=NOW() WHERE id=?",
                (used, plan_id),
            )
            if quota_bytes > 0 and used >= quota_bytes:
                overdue.append((plan_id, "квота исчерпана"))
            elif expires_at and expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
                overdue.append((plan_id, "срок истёк"))
        await d.commit()
    for plan_id, reason in overdue:
        await revoke_plan(db, plan_id, reason=reason)
        actions.append({"plan_id": plan_id, "reason": reason})
        logger.warning("[MTPROXY] plan=%s auto-revoked: %s", plan_id, reason)
    return actions
