# -*- coding: utf-8 -*-
"""Внутренний HTTP-мост веб-кабинета (Mini App) к платёжной логике бота.

Кабинет на deytt.space/tg живёт в процессе vpn-admin, но платёжный код
(Platega, реестр платежей, callback-обработчик) принадлежит боту. Вместо
дублирования vpn-admin просит этот loopback-эндпоинт создать платёж тем же
`create_payment`, что и кнопка «оплатить картой» в чате: payload, orderId и
обработка callback остаются идентичными.

Защита: bind 127.0.0.1 (callback-сервер бота) + общий секрет
MINIAPP_INTERNAL_TOKEN в заголовке X-Miniapp-Token.
"""

import logging
import secrets

from aiohttp import web

from config import MINIAPP_INTERNAL_TOKEN
from database import Database
from payments.platega import PlategaError, create_payment

logger = logging.getLogger(__name__)


def _json(payload: dict, status: int = 200) -> web.Response:
    return web.json_response(payload, status=status)


async def handle_miniapp_platega_checkout(request: web.Request, bot) -> web.Response:
    """POST /internal/miniapp/platega-checkout {tg_id, code, lang}."""
    expected = (MINIAPP_INTERNAL_TOKEN or "").strip()
    provided = (request.headers.get("X-Miniapp-Token") or "").strip()
    if not expected or not secrets.compare_digest(
        provided.encode("utf-8"), expected.encode("utf-8")
    ):
        return _json({"ok": False, "error": "forbidden"}, status=403)

    try:
        body = await request.json()
    except Exception:
        return _json({"ok": False, "error": "bad_json"}, status=400)
    if not isinstance(body, dict):
        return _json({"ok": False, "error": "bad_json"}, status=400)

    try:
        tg_id = int(body.get("tg_id", 0))
    except (TypeError, ValueError):
        return _json({"ok": False, "error": "bad_tg_id"}, status=400)
    code = str(body.get("code", ""))[:160]
    if tg_id <= 0 or not code:
        return _json({"ok": False, "error": "bad_request"}, status=400)

    from handlers._subscription import pricing

    if not pricing.resolve_purchase(code):
        return _json({"ok": False, "error": "payment_unavailable"}, status=400)

    user = await Database.get_user(tg_id)
    if not user:
        await Database.register_user(
            tg_id=tg_id,
            username=f"web_{tg_id}",
            first_name="Web User",
            auth_hash=secrets.token_urlsafe(16),
        )
        user = await Database.get_user(tg_id)
        if not user:
            return _json({"ok": False, "error": "not_registered"}, status=404)
    if user.get("blocked_at") is not None:
        return _json({"ok": False, "error": "blocked"}, status=403)

    purchase = await pricing.resolve_user_purchase(code, tg_id, user=user)
    if not purchase:
        return _json({"ok": False, "error": "payment_unavailable"}, status=400)
    tariff = purchase["tariff"]

    try:
        quote_id = await Database.create_checkout_quote(
            tg_id, code, purchase, "platega",
        )
        payment = await create_payment(
            tg_id=tg_id,
            username=user.get("username") or "user",
            tariff=tariff,
            tariff_code=code,
            quote_id=quote_id,
        )
    except PlategaError as error:
        logger.warning("[PAYMENTS] miniapp platega checkout failed tg_id=%s: %s", tg_id, error)
        return _json({"ok": False, "error": "checkout_unavailable"}, status=502)

    logger.info(
        "[PAYMENTS] miniapp platega payment created tg_id=%s code=%s id=%s",
        tg_id, code, payment.transaction_id,
    )
    return _json({
        "ok": True,
        "external_id": payment.transaction_id,
        "pay_url": payment.redirect_url,
        "amount": tariff["rubles"],
        "stars": tariff.get("stars", 0),
    })
