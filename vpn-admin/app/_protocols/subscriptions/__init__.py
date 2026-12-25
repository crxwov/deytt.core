"""Подписки: sing-box конфиг, AWG-параметры, Happ-роутинг-профиль."""

from app.protocols_shared import *  # noqa: F401,F403

from .awg import AwgSubscriptionMixin
from .clash import ClashSubscriptionMixin
from .routing import RoutingProfileMixin
from .singbox import SingboxSubscriptionMixin


class SubscriptionsMixin(
    SingboxSubscriptionMixin,
    AwgSubscriptionMixin,
    RoutingProfileMixin,
    ClashSubscriptionMixin,
):
    """Сборка SubscriptionsMixin из тематических под-миксинов."""
