"""Транспорты подключений: Hysteria2, VLESS, Trojan, Happ URIs, мульти-генерация.

Сборка ConnectionsMixin из тематических под-миксинов; публичный класс
импортируется из app._protocols (см. объект protocols в app/protocols.py).
"""

from app.protocols_shared import *  # noqa: F401,F403

from .happ import HappMixin
from .hysteria import HysteriaMixin
from .multi import MultiMixin
from .trojan import TrojanMixin
from .vless import VlessMixin


class ConnectionsMixin(HysteriaMixin, VlessMixin, TrojanMixin, HappMixin, MultiMixin):
    """Сборка ConnectionsMixin из тематических под-миксинов."""
