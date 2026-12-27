# -*- coding: utf-8 -*-
"""Stable facade for modular bot database repositories."""

from database_shared import Optional, asyncpg
from _database import (
    CoreMixin, UsersMixin, ClientsMixin, SupportMixin, SubscriptionsMixin,
    PromosMixin, ReferralsMixin, NotificationsMixin,
)


class Database(CoreMixin, UsersMixin, ClientsMixin, SupportMixin, SubscriptionsMixin, PromosMixin, ReferralsMixin, NotificationsMixin):
    _pool: Optional[asyncpg.Pool] = None
