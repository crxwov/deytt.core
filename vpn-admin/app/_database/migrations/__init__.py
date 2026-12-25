"""Идемпотентные стартовые миграции и seed профилей (разложены по доменам)."""

import json
import logging

import asyncpg

from app.awg_config import STANDARD_AWG_PARAMS_TEXT, STANDARD_AWG_PORT

from . import (
    awg,
    admin_security,
    base,
    mobile_pair,
    happ_devices,
    mtproxy,
    probe_history,
    plans,
    policies,
    profiles,
    runtime_settings,
    servers,
    support_messages,
    support_delivery,
    telemetry,
    payment_ledger,
    tariff_prices,
)

logger = logging.getLogger(__name__)


class MigrationMixin:

    async def _run_migrations(self) -> None:
        """Apply automatic schema migrations (доменные секции, см. пакет)."""
        try:
            async with self._pool.acquire() as conn:
                await base.apply(conn)
                await happ_devices.apply(conn)
                await profiles.apply(conn)
                await policies.apply(conn, seed=self._seed_default_profiles)
                await servers.apply(conn)
                await mtproxy.apply(conn)
                await plans.apply(conn)
                await awg.apply(conn)
                await runtime_settings.apply(conn)
                await probe_history.apply(conn)
                await mobile_pair.apply(conn)
                await support_messages.apply(conn)
                await support_delivery.apply(conn)
                await admin_security.apply(conn)
                await telemetry.apply(conn)
                await payment_ledger.apply(conn)
                await tariff_prices.apply(conn)
        except Exception:
            logger.exception("[DB MIGRATION ERROR] startup aborted")
            raise

    async def _seed_default_profiles(self, conn: asyncpg.Connection) -> None:
        """Seed default obfuscation profiles if table is empty."""
        profiles = [
            ("hysteria2", "apple_proxy", "Avito Proxy", "Маскировка под Avito",
             json.dumps({"masquerade_type": "proxy", "masquerade_url": "https://www.avito.ru",
                         "sni": "deytt.space", "obfs": "salamander", "rewrite_host": True}), 8443),
            ("hysteria2", "microsoft_proxy", "Microsoft Proxy", "Маскировка под Microsoft",
             json.dumps({"masquerade_type": "proxy", "masquerade_url": "https://www.microsoft.com",
                         "sni": "www.microsoft.com", "rewrite_host": True}), 8444),
            ("hysteria2", "google_proxy", "Google Proxy", "Маскировка под Google",
             json.dumps({"masquerade_type": "proxy", "masquerade_url": "https://www.google.com",
                         "sni": "www.google.com", "rewrite_host": True}), 8445),
            ("hysteria2", "cloudflare_proxy", "Cloudflare Proxy", "Маскировка под Cloudflare",
             json.dumps({"masquerade_type": "proxy", "masquerade_url": "https://www.cloudflare.com",
                         "sni": "www.cloudflare.com", "rewrite_host": True}), 8446),
            ("amneziawg", "default", "AWG 1.5", "Стандартный контур AmneziaWG 1.5",
             json.dumps({"awg_params": STANDARD_AWG_PARAMS_TEXT}),
             STANDARD_AWG_PORT),
        ]

        for protocol, name, display_name, description, config_json, port in profiles:
            await conn.execute(
                """INSERT INTO obfuscation_profiles
                   (protocol, name, display_name, description, config_json, port)
                   VALUES ($1, $2, $3, $4, $5, $6)
                   ON CONFLICT (name) DO NOTHING""",
                protocol, name, display_name, description, config_json, port,
            )
