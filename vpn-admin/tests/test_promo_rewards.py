import unittest

from app.promo_rewards import (
    PROMO_TARIFFS,
    normalize_promo_reward,
)


class PromoRewardTests(unittest.TestCase):

    def test_months_reward(self):
        reward = normalize_promo_reward("months", 6)

        self.assertEqual(
            reward,
            {
                "reward_type": "months",
                "reward_value": 6,
                "reward_tariff_code": None,
            },
        )

    def test_months_default_is_one(self):
        reward = normalize_promo_reward("months", "")

        self.assertEqual(reward["reward_value"], 1)

    def test_months_range(self):
        for value in (0, 61, -1):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    normalize_promo_reward("months", value)

    def test_unlimited_reward(self):
        reward = normalize_promo_reward(
            "unlimited",
            reward_value=999,
            reward_tariff_code="pro",
        )

        self.assertEqual(
            reward,
            {
                "reward_type": "unlimited",
                "reward_value": None,
                "reward_tariff_code": None,
            },
        )

    def test_tariff_reward(self):
        reward = normalize_promo_reward(
            "tariff",
            reward_tariff_code="PRO",
        )

        self.assertEqual(
            reward,
            {
                "reward_type": "tariff",
                "reward_value": None,
                "reward_tariff_code": "pro",
            },
        )

    def test_every_preset_tariff_is_allowed(self):
        for code in ("start", "plus", "pro", "family", "max", "ultra"):
            with self.subTest(code=code):
                reward = normalize_promo_reward(
                    "tariff",
                    reward_tariff_code=code,
                )
                self.assertEqual(
                    reward["reward_tariff_code"],
                    code,
                )

    def test_unknown_tariff_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_promo_reward(
                "tariff",
                reward_tariff_code="banana",
            )

    def test_unknown_reward_type_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_promo_reward("magic")

    def test_tariff_catalog_labels(self):
        self.assertEqual(
            PROMO_TARIFFS,
            {
                "start": "deytt./start",
                "plus": "deytt./plus",
                "pro": "deytt./pro",
                "family": "deytt./family",
                "max": "deytt./max",
                "ultra": "deytt./ultra",
            },
        )


if __name__ == "__main__":
    unittest.main()
