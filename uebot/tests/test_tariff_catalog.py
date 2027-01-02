from datetime import datetime, timedelta, timezone
import unittest

from tariff_catalog import (
    CUSTOM_DEVICE_PRICES,
    CUSTOM_MAX_DEVICES,
    PRESET_BY_DEVICES,
    PRESET_ORDER,
    PRESET_TARIFFS,
    RENEWAL_CUSTOM_DEVICE_PRICES,
    RENEWAL_PRESET_TARIFFS,
    calculate_custom_tariff,
    current_max_months,
    get_preset_tariff,
    is_renewal_pricing_active,
    list_preset_tariffs,
    resolve_subscription_device_limit,
    resolve_subscription_tariff_name,
    rub_to_stars,
    tariff_code_for_devices,
    tariff_name_for_devices,
)


class PresetTariffTests(unittest.TestCase):

    def test_preset_tariffs_exact_values(self):
        start = PRESET_TARIFFS["start"]
        self.assertEqual(start.name, "deytt./start")
        self.assertEqual(start.devices, 1)
        self.assertIsNone(start.traffic_gb)
        self.assertEqual(start.months, 1)
        self.assertEqual(start.price_rub, 59)

        plus = PRESET_TARIFFS["plus"]
        self.assertEqual(plus.name, "deytt./plus")
        self.assertEqual(plus.devices, 3)
        self.assertIsNone(plus.traffic_gb)
        self.assertEqual(plus.months, 1)
        self.assertEqual(plus.price_rub, 109)

        pro = PRESET_TARIFFS["pro"]
        self.assertEqual(pro.name, "deytt./pro")
        self.assertEqual(pro.devices, 5)
        self.assertIsNone(pro.traffic_gb)
        self.assertEqual(pro.months, 1)
        self.assertEqual(pro.price_rub, 179)

        family = PRESET_TARIFFS["family"]
        self.assertEqual(family.name, "deytt./family")
        self.assertEqual(family.devices, 10)
        self.assertEqual(family.price_rub, 299)

        maximum = PRESET_TARIFFS["max"]
        self.assertEqual(maximum.name, "deytt./max")
        self.assertEqual(maximum.devices, 20)
        self.assertEqual(maximum.price_rub, 499)

        ultra = PRESET_TARIFFS["ultra"]
        self.assertEqual(ultra.name, "deytt./ultra")
        self.assertEqual(ultra.devices, 30)
        self.assertIsNone(ultra.traffic_gb)
        self.assertEqual(ultra.months, 1)
        self.assertEqual(ultra.price_rub, 699)

    def test_preset_stars(self):
        self.assertEqual(
            [PRESET_TARIFFS[code].price_stars for code in PRESET_ORDER],
            [81, 149, 244, 407, 679, 951],
        )

    def test_preset_order(self):
        self.assertEqual(
            [t.code for t in list_preset_tariffs()],
            list(PRESET_ORDER),
        )

    def test_unknown_preset_is_rejected(self):
        with self.assertRaises(ValueError):
            get_preset_tariff("banana")

    def test_preset_snapshot(self):
        snapshot = get_preset_tariff("pro").to_snapshot()

        self.assertEqual(
            snapshot,
            {
                "code": "pro",
                "name": "deytt./pro",
                "devices": 5,
                "traffic_gb": None,
                "months": 1,
                "price_rub": 179,
                "price_stars": 244,
            },
        )

    def test_device_grid_names_and_interpolated_prices(self):
        self.assertEqual(
            PRESET_BY_DEVICES,
            {1: "start", 3: "plus", 5: "pro", 10: "family", 20: "max", 30: "ultra"},
        )
        self.assertEqual(CUSTOM_MAX_DEVICES, 30)
        self.assertEqual(tariff_code_for_devices(10), "family")
        self.assertEqual(tariff_code_for_devices(11), "custom")
        self.assertEqual(tariff_name_for_devices(20), "deytt./max")
        self.assertEqual(
            [CUSTOM_DEVICE_PRICES[count]["rubles"] for count in (1, 2, 3, 10, 11, 20, 30)],
            [59, 84, 109, 299, 319, 499, 699],
        )
        self.assertTrue(all(
            price["stars"] == rub_to_stars(price["rubles"])
            for price in CUSTOM_DEVICE_PRICES.values()
        ))

    def test_legacy_and_snapshot_subscription_limits(self):
        self.assertEqual(resolve_subscription_device_limit({
            "subscription_tariff_code": "ultra", "subscription_device_limit": None,
        }), 10)
        self.assertEqual(resolve_subscription_tariff_name({
            "subscription_tariff_code": "ultra", "subscription_device_limit": None,
        }), "deytt./family")
        self.assertEqual(resolve_subscription_device_limit({
            "subscription_tariff_code": "ultra", "subscription_device_limit": 7,
        }), 7)
        self.assertIsNone(resolve_subscription_device_limit({
            "subscription_tariff_code": "custom_3_1",
            "subscription_unlimited_devices": True,
            "subscription_device_limit": 3,
        }))


class StarsTests(unittest.TestCase):

    def test_reference_conversion(self):
        self.assertEqual(rub_to_stars(49), 67)
        self.assertEqual(rub_to_stars(50), 68)
        self.assertEqual(rub_to_stars(89), 122)
        self.assertEqual(rub_to_stars(250), 340)

    def test_negative_price_is_rejected(self):
        with self.assertRaises(ValueError):
            rub_to_stars(-1)


class CustomTariffTests(unittest.TestCase):

    def test_custom_minimum(self):
        tariff = calculate_custom_tariff(
            devices=1,
            traffic_gb=50,
            months=1,
        )

        self.assertEqual(tariff.monthly_price_rub, 59)
        self.assertEqual(tariff.subtotal_rub, 59)
        self.assertEqual(tariff.discount_percent, 0)
        self.assertEqual(tariff.total_price_rub, 59)
        self.assertEqual(tariff.price_stars, 81)

    def test_four_devices_200gb_six_months(self):
        tariff = calculate_custom_tariff(
            devices=4,
            traffic_gb=200,
            months=6,
        )

        self.assertEqual(tariff.monthly_price_rub, 144)
        self.assertEqual(tariff.subtotal_rub, 1089)
        self.assertEqual(tariff.discount_percent, 0)
        self.assertEqual(tariff.total_price_rub, 1089)
        self.assertEqual(tariff.price_stars, 1486)

    def test_unlimited(self):
        tariff = calculate_custom_tariff(
            devices=30,
            traffic_gb=None,
            months=1,
        )

        self.assertTrue(tariff.unlimited_traffic)
        self.assertEqual(tariff.monthly_price_rub, 699)
        self.assertEqual(tariff.total_price_rub, 699)
        self.assertEqual(tariff.price_stars, 951)

    def test_term_discounts(self):
        cases = {1: 0, 3: 0, 6: 0}

        for months, discount in cases.items():
            with self.subTest(months=months):
                tariff = calculate_custom_tariff(
                    devices=1,
                    traffic_gb=50,
                    months=months,
                )
                self.assertEqual(
                    tariff.discount_percent,
                    discount,
                )

    def test_invalid_device_counts(self):
        for devices in (0, 31, -1):
            with self.subTest(devices=devices):
                with self.assertRaises(ValueError):
                    calculate_custom_tariff(
                        devices=devices,
                        traffic_gb=50,
                        months=1,
                    )

    def test_legacy_traffic_argument_is_ignored(self):
        for traffic in (40, 501, 55, -10):
            with self.subTest(traffic=traffic):
                tariff = calculate_custom_tariff(
                    devices=1,
                    traffic_gb=traffic,
                    months=1,
                )
                self.assertIsNone(tariff.traffic_gb)

    def test_invalid_months(self):
        for months in (0, 37, 48, -1):
            with self.subTest(months=months):
                with self.assertRaises(ValueError):
                    calculate_custom_tariff(
                        devices=1,
                        traffic_gb=50,
                        months=months,
                    )

    def test_custom_snapshot(self):
        snapshot = calculate_custom_tariff(
            devices=4,
            traffic_gb=200,
            months=6,
        ).to_snapshot()

        self.assertEqual(snapshot["devices"], 4)
        self.assertIsNone(snapshot["traffic_gb"])
        self.assertEqual(snapshot["months"], 6)
        self.assertEqual(snapshot["monthly_price_rub"], 144)
        self.assertEqual(snapshot["subtotal_rub"], 1089)
        self.assertEqual(snapshot["discount_percent"], 0)
        self.assertEqual(snapshot["total_price_rub"], 1089)
        self.assertEqual(snapshot["price_stars"], 1486)

    def test_scheduled_jan1_cutover_and_renewal_prices(self):
        msk = timezone(timedelta(hours=3))
        before = datetime(2026, 12, 31, 23, 59, 59, tzinfo=msk)
        after = datetime(2027, 1, 1, 0, 0, 0, tzinfo=msk)

        self.assertFalse(is_renewal_pricing_active(before))
        self.assertEqual(current_max_months(before), 6)
        self.assertTrue(is_renewal_pricing_active(after))
        self.assertEqual(current_max_months(after), 36)

        self.assertEqual(
            [RENEWAL_PRESET_TARIFFS[code].price_rub for code in PRESET_ORDER],
            [89, 149, 229, 369, 599, 799],
        )

        # Before Jan 1: 7 months rejected, old price for all months
        with self.assertRaises(ValueError):
            calculate_custom_tariff(devices=1, traffic_gb=None, months=7, now=before)
        pre = calculate_custom_tariff(devices=1, traffic_gb=None, months=3, now=before, first_month_eligible=True)
        self.assertEqual(pre.total_price_rub, 59 * 3)

        # On/after Jan 1: 12 and 36 months allowed
        new_1m = calculate_custom_tariff(devices=1, traffic_gb=None, months=1, now=after, first_month_eligible=True)
        self.assertEqual(new_1m.total_price_rub, 59)
        new_3m = calculate_custom_tariff(devices=1, traffic_gb=None, months=3, now=after, first_month_eligible=True)
        self.assertEqual(new_3m.total_price_rub, 59 + 89 * 2)
        renew_1m = calculate_custom_tariff(devices=1, traffic_gb=None, months=1, now=after, first_month_eligible=False)
        self.assertEqual(renew_1m.total_price_rub, 89)
        renew_12m = calculate_custom_tariff(devices=1, traffic_gb=None, months=12, now=after, first_month_eligible=False)
        self.assertEqual(renew_12m.total_price_rub, 89 * 12)
        renew_36m = calculate_custom_tariff(devices=30, traffic_gb=None, months=36, now=after, first_month_eligible=False)
        self.assertEqual(renew_36m.total_price_rub, 799 * 36)
        self.assertEqual(RENEWAL_CUSTOM_DEVICE_PRICES[30]["rubles"], 799)


if __name__ == "__main__":
    unittest.main()
