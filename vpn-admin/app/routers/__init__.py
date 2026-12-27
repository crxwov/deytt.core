# ruff: noqa: F401, F403, F405
"""FastAPI route composition split by administrative and public domains."""

from fastapi import APIRouter

from .shared import *  # noqa: F401,F403
from .operations import register as register_operations
from .clients import register as register_clients
from .profiles import register as register_profiles
from .subscriptions import register as register_subscriptions
from .tg import register as register_tg_miniapp
from .user_detail import register as register_user_detail
from .hysteria_auth import register as register_hysteria_auth
from .system import register as register_system
from .user_security import register as register_user_security
from .marketing import register_admin as register_marketing_admin
from .marketing import register_public as register_marketing_public
from .tg_proxies import register as register_tg_proxies
from .external_probe import register as register_external_probe
from .admin_security import register as register_admin_security
from .support_admin import register as register_support_admin
from .payments_admin import register as register_payments_admin
from .tariffs_admin import register as register_tariff_admin
from .notifications_admin import register as register_notifications_admin
from .telegram_operations import register as register_telegram_operations


def register_routes(app):
    admin = APIRouter(prefix="/admin")
    register_operations(admin)
    register_clients(admin)
    register_profiles(admin)
    register_user_detail(admin)
    register_system(admin)
    register_user_security(admin)
    register_marketing_admin(admin)
    register_tg_proxies(admin)
    register_admin_security(admin)
    register_support_admin(admin)
    register_payments_admin(admin)
    register_tariff_admin(admin)
    register_notifications_admin(admin)
    register_telegram_operations(admin)
    app.include_router(admin)

    # VPN and campaign visitor endpoints intentionally stay public.
    register_subscriptions(app)
    # Кабинет Telegram Mini App: свои сессии по initData, вне админ-гардов.
    register_tg_miniapp(app)
    register_hysteria_auth(app)
    register_marketing_public(app)
    register_external_probe(app)
