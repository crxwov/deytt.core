"""Политики: чистка промокодов, seed профилей, апгрейд канонических профилей."""

import json

from app.awg_config import STANDARD_AWG_PARAMS_TEXT, STANDARD_AWG_PORT
from app._database.shared import logger


async def apply(conn, seed) -> None:
        await conn.execute(
            "UPDATE promo_codes SET is_active=FALSE "
            "WHERE code='2w2pw' AND reward_type='unlimited' AND is_active=TRUE"
        )

        count = await conn.fetchval("SELECT COUNT(*) FROM obfuscation_profiles")
        if count == 0:
            await seed(conn)
            logger.info("[DB] Default obfuscation profiles seeded")
        else:
            logger.info("[DB] Obfuscation profiles table ready (%d profiles)", count)

        # Existing installations already have profiles, so the current
        # canonical AWG profile must be upgraded outside the seed-only path.
        await conn.execute(
            """UPDATE obfuscation_profiles
               SET display_name=$1, description=$2, config_json=$3, port=$4,
                   updated_at=NOW()
               WHERE protocol='amneziawg' AND name='default'""",
            "AWG 1.5",
            "Стандартный контур AmneziaWG 1.5",
            json.dumps({"awg_params": STANDARD_AWG_PARAMS_TEXT}),
            STANDARD_AWG_PORT,
        )
        await conn.execute(
            """UPDATE obfuscation_profiles
               SET is_active=FALSE, updated_at=NOW()
               WHERE protocol='amneziawg' AND name IN ('aggressive', 'light')"""
        )

        await conn.execute(
            """UPDATE obfuscation_profiles
               SET display_name=$1, description=$2, config_json=$3,
                   updated_at=NOW()
               WHERE protocol='hysteria2' AND name='apple_proxy'""",
            "Avito Proxy",
            "Маскировка под Avito",
            json.dumps({
                "masquerade_type": "proxy",
                "masquerade_url": "https://www.avito.ru",
                "sni": "deytt.space",
                "obfs": "salamander",
                "rewrite_host": True,
            }),
        )

