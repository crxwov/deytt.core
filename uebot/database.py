# -*- coding: utf-8 -*-
"""Stable facade for modular bot database repositories."""

from database_shared import *  # noqa: F401,F403
from _database import (
    CoreMixin, UsersMixin, ClientsMixin, SupportMixin, SubscriptionsMixin,
    PromosMixin, ReferralsMixin, NotificationsMixin,
)


class Database(CoreMixin, UsersMixin, ClientsMixin, SupportMixin, SubscriptionsMixin, PromosMixin, ReferralsMixin, NotificationsMixin):
    _pool: Optional[asyncpg.Pool] = None
