"""Ценообразование веб-кабинета (Mini App) — зеркало логики uebot.

Функции портированы из uebot/handlers/_subscription/pricing.py и
uebot/config.py (TARIFFS/CUSTOM_TARIFFS_BY_DEVICES), чтобы кабинет считал
ровно те же цены, что бот проверяет в pre_checkout. Бот остаётся
единственным, кто начисляет подписку; несовпадение цены кабинет не «чинит»,
а уходит в отказ (fail closed на стороне бота).

`app/tariff_catalog.py` — побайтовая копия uebot/tariff_catalog.py;
её синхронность проверяет tests/test_tariff_parity.py.
"""

from __future__ import annotations

from datetime import datetime
from math import ceil

from app.tariff_catalog import (
    AWG_BASE_GB,
    CUSTOM_MAX_DEVICES,
    CUSTOM_MAX_MONTHS,
    CUSTOM_MIN_DEVICES,
    CUSTOM_DEVICE_PRICES,
    PRESET_ORDER,
    PRESET_TARIFFS,
    RENEWAL_CUSTOM_DEVICE_PRICES,
    RENEWAL_PRESET_TARIFFS,
    compute_subscription_price,
    current_max_months,
    encode_awg_addon,
    encode_proxy_addon,
    is_renewal_pricing_active,
    split_purchase_addons,
    tariff_name_for_devices,
)

def _load_tariffs() -> dict[str, dict]:
    return {
        code: {
            "name": tariff.name,
            "devices": tariff.devices,
            "months": tariff.months,
            "rubles": tariff.price_rub,
            "stars": tariff.price_stars,
        }
        for code, tariff in PRESET_TARIFFS.items()
    }


def _load_custom_by_devices(tariffs: dict[str, dict]) -> dict[int, dict]:
    # Копия сборки из uebot/config.py: якоря кастомных цен совпадают с пресетами.
    custom = {devices: dict(prices) for devices, prices in CUSTOM_DEVICE_PRICES.items()}
    for tariff in tariffs.values():
        custom[tariff["devices"]]["stars"] = tariff["stars"]
    return custom


TARIFFS = _load_tariffs()
CUSTOM_TARIFFS_BY_DEVICES = _load_custom_by_devices(TARIFFS)

CUSTOM_MIN_MONTHS = 1


def custom_tariff(
    code: str, custom_prices: dict | None = None, *,
    first_month_eligible: bool = True, now: datetime | None = None,
) -> dict | None:
    """Код `custom_{devices}_{months}` — покупка собранного плана целиком."""
    parts = code.split("_")
    if len(parts) != 3 or parts[0] != "custom":
        return None
    try:
        devices, months = int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if not CUSTOM_MIN_DEVICES <= devices <= CUSTOM_MAX_DEVICES or not 1 <= months <= current_max_months(now):
        return None
    base_prices = custom_prices or CUSTOM_TARIFFS_BY_DEVICES
    rubles, stars = compute_subscription_price(
        devices, months, base_prices, RENEWAL_CUSTOM_DEVICE_PRICES,
        first_month_eligible=first_month_eligible, now=now,
    )
    return {
        "name": tariff_name_for_devices(devices), "devices": devices, "months": months,
        "rubles": rubles, "stars": stars,
    }


def device_addon_tariff(
    current: int, target: int, days: int, custom_prices: dict | None = None, *,
    now: datetime | None = None,
) -> dict | None:
    """Докупка устройств на остаток срока активной подписки."""
    if not CUSTOM_MIN_DEVICES <= current < target <= CUSTOM_MAX_DEVICES or not 1 <= days <= 1095:
        return None
    prices = RENEWAL_CUSTOM_DEVICE_PRICES if is_renewal_pricing_active(now) else (custom_prices or CUSTOM_TARIFFS_BY_DEVICES)
    before, after = prices[current], prices[target]
    return {
        "name": tariff_name_for_devices(target), "devices": target, "months": 0,
        "rubles": max(20, ceil((after["rubles"] - before["rubles"]) * days / 30)),
        "stars": max(1, ceil((after["stars"] - before["stars"]) * days / 30)),
        "device_limit": target, "preserve_expiry": True, "kind": "devices",
    }


def time_addon_tariff(
    devices: int, months: int, custom_prices: dict | None = None, *,
    now: datetime | None = None,
) -> dict | None:
    """Продление активной подписки на N месяцев."""
    if not CUSTOM_MIN_DEVICES <= devices <= CUSTOM_MAX_DEVICES or not 1 <= months <= current_max_months(now):
        return None
    prices = RENEWAL_CUSTOM_DEVICE_PRICES if is_renewal_pricing_active(now) else (custom_prices or CUSTOM_TARIFFS_BY_DEVICES)
    monthly = prices[devices]
    return {
        "name": tariff_name_for_devices(devices), "devices": devices, "months": months,
        "rubles": monthly["rubles"] * months, "stars": monthly["stars"] * months,
        "device_limit": devices, "preserve_expiry": False, "kind": "time",
    }


def upgrade_tariff(
    current: int, extra: int, days: int, months: int,
    custom_prices: dict | None = None, *, now: datetime | None = None,
) -> dict | None:
    """Bot's combined device difference plus renewal at the new device limit."""
    target = current + extra
    if (not CUSTOM_MIN_DEVICES <= current <= CUSTOM_MAX_DEVICES
            or not CUSTOM_MIN_DEVICES <= target <= CUSTOM_MAX_DEVICES
            or not 0 <= months <= current_max_months(now) or extra < 0):
        return None
    if extra == 0 and months == 0:
        return None
    rubles, stars = 0, 0
    if extra > 0:
        device_part = device_addon_tariff(current, target, days, custom_prices, now=now)
        if not device_part:
            return None
        rubles += device_part["rubles"]
        stars += device_part["stars"]
    if months > 0:
        time_part = time_addon_tariff(target, months, custom_prices, now=now)
        if not time_part:
            return None
        rubles += time_part["rubles"]
        stars += time_part["stars"]
    return {
        "name": tariff_name_for_devices(target), "devices": target, "months": months,
        "rubles": max(20, rubles) if rubles > 0 else 0,
        "stars": stars, "device_limit": target,
        "preserve_expiry": months == 0, "kind": "upgrade",
    }


def custom_purchase_code(
    devices: int, months: int, proxy_gb: int = 0, awg_extra_gb: int = 0, *,
    now: datetime | None = None,
) -> str | None:
    """Use the bot's canonical custom code and shared addon encoders."""
    if not 0 <= devices <= CUSTOM_MAX_DEVICES or not 1 <= months <= current_max_months(now):
        return None
    if devices == 0 and proxy_gb <= 0:
        return None
    if proxy_gb < 0 or proxy_gb > 200 or proxy_gb % 10:
        return None
    if awg_extra_gb < 0 or awg_extra_gb > 200 or awg_extra_gb % 10:
        return None
    return f"custom_{devices}_{months}" + encode_awg_addon(awg_extra_gb, months) + (
        encode_proxy_addon(proxy_gb, months) if proxy_gb else ""
    )


def _price_tables(price_catalog: dict | None) -> tuple[dict, dict] | None:
    if price_catalog is None:
        return TARIFFS, CUSTOM_TARIFFS_BY_DEVICES
    try:
        tariffs = {
            code: {**tariff, **price_catalog["presets"][code]}
            for code, tariff in TARIFFS.items()
        }
        custom_prices = {
            devices: {**tariff, **price_catalog["custom"][str(devices)]}
            for devices, tariff in CUSTOM_TARIFFS_BY_DEVICES.items()
        }
    except (KeyError, TypeError):
        return None
    return tariffs, custom_prices


def resolve_tariff(
    code: str, price_catalog: dict | None = None, *,
    first_month_eligible: bool = True, now: datetime | None = None,
) -> dict | None:
    """Полное зеркало pricing._tariff из бота."""
    tables = _price_tables(price_catalog)
    if tables is None:
        return None
    tariffs, custom_prices = tables
    preset = tariffs.get(code)
    if preset:
        if is_renewal_pricing_active(now) and not first_month_eligible and code in RENEWAL_PRESET_TARIFFS:
            renewal = RENEWAL_PRESET_TARIFFS[code]
            return {**preset, "rubles": renewal.price_rub, "stars": renewal.price_stars}
        return preset
    tariff = custom_tariff(code, custom_prices, first_month_eligible=first_month_eligible, now=now)
    if tariff:
        return tariff
    parts = code.split("_")
    if len(parts) == 6 and parts[:2] == ["custom", "upgrade"]:
        try:
            current, target, days, months = (int(part) for part in parts[2:6])
        except ValueError:
            return None
        return upgrade_tariff(current, target - current, days, months, custom_prices, now=now)
    if len(parts) == 6 and parts[:3] == ["custom", "add", "devices"]:
        try:
            return device_addon_tariff(
                int(parts[3]), int(parts[4]), int(parts[5]), custom_prices, now=now,
            )
        except ValueError:
            return None
    if len(parts) == 5 and parts[:3] == ["custom", "add", "time"]:
        try:
            return time_addon_tariff(int(parts[3]), int(parts[4]), custom_prices, now=now)
        except ValueError:
            return None
    return None


def resolve_purchase(
    code: str, price_catalog: dict | None = None, *,
    first_month_eligible: bool = True, now: datetime | None = None,
) -> dict | None:
    """Mirror bot purchase resolution; shared catalog owns addon prices."""
    try:
        base_code, proxy_addon, awg_addon = split_purchase_addons(code)
    except ValueError:
        return None
    if base_code == "proxy_only" or base_code.startswith("custom_0_"):
        if not proxy_addon or awg_addon:
            return None
        if base_code.startswith("custom_0_"):
            try:
                custom_months = int(base_code.split("_")[2])
            except (IndexError, ValueError):
                return None
            if custom_months != proxy_addon["months"]:
                return None
        tariff = {
            "name": "deytt./mt", "devices": 0, "months": proxy_addon["months"],
            "rubles": proxy_addon["rubles"], "stars": proxy_addon["stars"],
            "kind": "proxy_only", "device_limit": 0,
        }
        return {
            "tariff": tariff, "base_code": base_code,
            "proxy_addon": proxy_addon, "awg_addon": None,
        }
    tariff = resolve_tariff(
        base_code, price_catalog,
        first_month_eligible=first_month_eligible, now=now,
    )
    if not tariff or ((proxy_addon or awg_addon) and tariff.get("kind")):
        return None
    total = dict(tariff)
    total["awg_quota_gb"] = AWG_BASE_GB + (awg_addon["gb"] if awg_addon else 0)
    if proxy_addon or awg_addon:
        for addon in (proxy_addon, awg_addon):
            if addon:
                total["rubles"] += addon["rubles"]
                total["stars"] += addon["stars"]
        total["proxy_addon"] = proxy_addon
        total["awg_addon"] = awg_addon
    return {
        "tariff": total, "base_code": base_code,
        "proxy_addon": proxy_addon, "awg_addon": awg_addon,
    }


def purchase_display_name(purchase: dict) -> str:
    tariff = purchase["tariff"]
    if tariff.get("kind") == "proxy_only":
        return "deytt./mt"
    name = str(tariff.get("name") or "deytt./custom")
    if (purchase.get("proxy_addon") or purchase.get("awg_addon")) and not name.endswith("*"):
        name += "*"
    return name


def apply_discount(tariff: dict, percent: int) -> dict:
    """Return a discounted quote without mutating the shared tariff catalog."""
    percent = max(0, min(90, int(percent or 0)))
    discounted = dict(tariff)
    if percent:
        discounted["rubles"] = max(1, round(tariff["rubles"] * (100 - percent) / 100))
        discounted["stars"] = max(1, round(tariff["stars"] * (100 - percent) / 100))
        discounted["discount_percent"] = percent
    return discounted


def stars_payment_matches(tariff: dict | None, currency: str, amount: int) -> bool:
    return bool(tariff and currency == "XTR" and amount == tariff["stars"])


def tariff_catalog_public(price_catalog: dict | None = None) -> list[dict]:
    """Витрина тарифов для кабинета: пресеты в каноническом порядке."""
    tables = _price_tables(price_catalog)
    if tables is None:
        return []
    tariffs, _ = tables
    return [
        {"code": code, **tariffs[code]}
        for code in PRESET_ORDER
    ]
