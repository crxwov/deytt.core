"""Веб-кабинет Telegram Mini App (deytt.space/tg): JSON API /api/tg/*.

Аутентификация — подпись initData того же бота (см. app.telegram_webapp),
после проверки выдаётся короткий session-токен в заголовок X-TG-App-Token.
Кабинет НЕ начисляет подписки: счета Stars создаются через createInvoiceLink,
а pre_checkout/successful_payment и Platega-callback обрабатывает uebot —
своими payload-кодами («subscription:{code}»). Цены здесь зеркалятся из
ботовского прайсинга (app/miniapp_pricing) и при расхождении бот откажет.

Маршруты разложены по группам (auth/me/keys/catalog/promo/settings/support),
общие хелперы — в common/session/bot_api/profile/catalog/promo.
"""

from __future__ import annotations

from fastapi import APIRouter

from . import auth, catalog, keys, me, mobile_diagnostics, mobile_pair, promo, proxy, session, settings, support, traffic
from .catalog import _resolve_checkout_code
from .common import _iso, _subscription_device_limit
from .profile import _profile_payload
from .models import CheckoutBody

__all__ = ["register", "_iso", "_profile_payload", "_resolve_checkout_code", "_subscription_device_limit", "CheckoutBody"]


def register(app):
    """Подключить все маршруты /api/tg/* на главный FastAPI app."""
    api = APIRouter()
    auth.register(api)
    session.register(api)
    me.register(api)
    keys.register(api)
    catalog.register(api)
    promo.register(api)
    settings.register(api)
    support.register(api)
    traffic.register(api)
    proxy.register(api)
    mobile_pair.register(api)
    mobile_diagnostics.register(api)
    app.include_router(api)
