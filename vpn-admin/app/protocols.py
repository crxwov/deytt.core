# ruff: noqa: F401, F403, F405
"""Stable facade for modular VPN protocol services."""

from app.protocols_shared import *  # noqa: F401,F403
from app._protocols import ProfilesMixin, AwgMixin, ConnectionsMixin, StatsMixin, SubscriptionsMixin


class ProtocolManager(ProfilesMixin, AwgMixin, ConnectionsMixin, StatsMixin, SubscriptionsMixin):
    def __init__(self):
        self._stats_cache = {"data": {}, "ts": 0}
        self._profiles_cache: Dict[str, list] = {}
        self._profiles_ts: float = 0


protocols = ProtocolManager()
