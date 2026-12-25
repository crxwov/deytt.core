"""HTTP-клиент бот → vpn-admin (выдача и учёт прокси-планов).

Панель — единственный владелец ключей (MTProto по узлам, квоты AmneziaWG);
бот зовёт внутренние loopback-эндпоинты с заголовком X-Internal-Token
(тот же секрет, что в miniapp-мосте панель→бот). Выдача должна быть
идемпотентной: повторный зов после успешной оплаты продлевает план,
а не плодит дубли — это свойство самой панели.
"""

from __future__ import annotations

import logging

import aiohttp
from config import MINIAPP_INTERNAL_TOKEN, VPN_ADMIN_INTERNAL_URL

logger = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=60)  # выдача ждёт SSH-деплой на 4 узла


class AdminPanelError(RuntimeError):
    pass


async def _request(method: str, path: str, *, json_body: dict | None = None,
                   params: dict | None = None) -> dict:
    if not MINIAPP_INTERNAL_TOKEN:
        raise AdminPanelError("MINIAPP_INTERNAL_TOKEN не настроен")
    headers = {"X-Internal-Token": MINIAPP_INTERNAL_TOKEN}
    async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
        try:
            async with session.request(method, f"{VPN_ADMIN_INTERNAL_URL}{path}",
                                       json=json_body, headers=headers,
                                       params=params) as resp:
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise AdminPanelError(f"панель не ответила: {path}") from exc
    if not isinstance(data, dict):
        raise AdminPanelError("ответ панели не объект JSON")
    if resp.status >= 400:
        raise AdminPanelError(data.get("error") or f"панель вернула HTTP {resp.status}")
    return data


async def issue_proxy_plan(tg_id: int, months: int, gb: int | None = None,
                           note: str = "bot", operation_id: str | None = None,
                           days: int | None = None,
                           unlimited_traffic: bool = False,
                           unlimited_time: bool = False) -> dict:
    """Выдать/продлить общий план прокси на все узлы. gb=None — дефолт панели
    (MTPROXY_PLAN_DEFAULT_GB). Возвращает issued + status: из них бот берёт
    ссылки и итоговую квоту."""
    body = {"tg_id": int(tg_id), "months": int(months), "note": note}
    if gb:
        body["quota_gb"] = int(gb)
    if days is not None:
        body["days"] = int(days)
    if unlimited_traffic:
        body["unlimited_traffic"] = True
    if unlimited_time:
        body["unlimited_time"] = True
    if operation_id:
        body["idempotency_key"] = str(operation_id)
    return await _request("POST", "/admin/api/internal/proxy-plans", json_body=body)


async def issue_awg_plan(tg_id: int, months: int, quota_gb: int | None = None,
                         operation_id: str | None = None,
                         unlimited_traffic: bool = False,
                         unlimited_time: bool = False) -> dict:
    """Выдать/продлить AWG с точной месячной квотой.

    ``quota_gb=None`` оставлен для промо и старых внутренних вызовов; платёжный
    поток всегда передаёт рассчитанный объём из кода покупки.
    """
    body = {"tg_id": int(tg_id), "months": int(months)}
    if quota_gb is not None:
        body["quota_gb"] = int(quota_gb)
    if unlimited_traffic:
        body["unlimited_traffic"] = True
    if unlimited_time:
        body["unlimited_time"] = True
    if operation_id:
        body["idempotency_key"] = str(operation_id)
    return await _request("POST", "/admin/api/internal/awg-plans",
                          json_body=body)


async def revoke_user_plans(tg_id: int, reason: str = "") -> dict:
    """Отозвать фактические прокси- и AWG-планы после отмены платежа."""
    return await _request(
        "POST",
        "/admin/api/internal/user-plans/revoke",
        json_body={"tg_id": int(tg_id), "reason": str(reason)[:255]},
    )


async def traffic_summary(tg_id: int) -> dict:
    """Сводка расхода по обеим квотам для экрана «Мой трафик»."""
    return await _request("GET", "/admin/api/internal/traffic-summary",
                          params={"tg_id": int(tg_id)})
