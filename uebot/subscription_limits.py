"""Shared subscription device-limit resolution for the bot."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from tariff_catalog import resolve_subscription_device_limit


def subscription_device_limit(
    user: Mapping[str, Any], tariffs: Mapping[str, Mapping[str, Any]] | None = None,
) -> int | None:
    """Keep existing bot callers on the shared tariff catalog rules."""
    return resolve_subscription_device_limit(user, tariffs)
