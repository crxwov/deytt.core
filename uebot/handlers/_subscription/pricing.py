# -*- coding: utf-8 -*-
"""Ценообразование: кастомный тариф, докупки устройств и времени, контракты покупки."""

from datetime import datetime, timezone
from decimal import Decimal
from math import ceil

from config import CUSTOM_TARIFFS_BY_DEVICES, TARIFFS
from subscription_limits import subscription_device_limit
from tariff_catalog import (
    AWG_BASE_GB,
    CUSTOM_MAX_DEVICES,
    PRESET_BY_DEVICES,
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

# Raw callbacks lack quote snapshots, so their pre-grid entitlements must stay fixed.
_LEGACY_PRESET_PRICES = {
    "start": (1, 59, 78), "plus": (3, 107, 142),
    "pro": (5, 179, 238), "ultra": (10, 299, 396),
}
_LEGACY_TARIFFS = {
    code: {
        **TARIFFS[code], "devices": devices,
        "rubles": rubles, "stars": stars,
    }
    for code, (devices, rubles, stars) in _LEGACY_PRESET_PRICES.items()
}
_LEGACY_CUSTOM_PRICES = {
    devices: {"rubles": rubles, "stars": stars}
    for devices, rubles, stars in (
        (1, 59, 78), (2, 83, 111), (3, 107, 142), (4, 143, 190),
        (5, 179, 238), (6, 203, 269), (7, 227, 302),
        (8, 251, 333), (9, 275, 365), (10, 299, 396),
    )
}
_LEGACY_CUSTOM_PRICES.update({
    devices: prices for devices, prices in CUSTOM_TARIFFS_BY_DEVICES.items()
    if devices > 10
})


def _custom_tariff(
    code: str, custom_prices: dict | None = None, *,
    first_month_eligible: bool = True, now: datetime | None = None,
) -> dict | None:
    parts = code.split("_")
    if len(parts) != 3 or parts[0] != "custom":
        return None
    try:
        devices, months = int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if not 1 <= devices <= CUSTOM_MAX_DEVICES or not 1 <= months <= current_max_months(now):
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


def _device_addon_tariff(
    current: int, target: int, days: int, custom_prices: dict | None = None, *,
    now: datetime | None = None,
) -> dict | None:
    if not 1 <= current < target <= CUSTOM_MAX_DEVICES or not 1 <= days <= 1095:
        return None
    if is_renewal_pricing_active(now):
        prices = RENEWAL_CUSTOM_DEVICE_PRICES
    else:
        prices = custom_prices or CUSTOM_TARIFFS_BY_DEVICES
    before, after = prices[current], prices[target]
    return {
        "name": tariff_name_for_devices(target), "devices": target, "months": 0,
        "rubles": max(20, ceil((after["rubles"] - before["rubles"]) * days / 30)),
        "stars": max(1, ceil((after["stars"] - before["stars"]) * days / 30)),
        "device_limit": target, "preserve_expiry": True, "kind": "devices",
    }


def _time_addon_tariff(
    devices: int, months: int, custom_prices: dict | None = None, *,
    now: datetime | None = None,
) -> dict | None:
    if not 1 <= devices <= CUSTOM_MAX_DEVICES or not 1 <= months <= current_max_months(now):
        return None
    prices = RENEWAL_CUSTOM_DEVICE_PRICES if is_renewal_pricing_active(now) else (custom_prices or CUSTOM_TARIFFS_BY_DEVICES)
    monthly = prices[devices]
    return {
        "name": tariff_name_for_devices(devices), "devices": devices, "months": months,
        "rubles": monthly["rubles"] * months, "stars": monthly["stars"] * months,
        "device_limit": devices, "preserve_expiry": False, "kind": "time",
    }


def _upgrade_tariff(
    current: int, extra: int, days: int, months: int,
    custom_prices: dict | None = None, *, now: datetime | None = None,
) -> dict | None:
    """Апгрейд текущей подписки: доплата за разницу устройств за остаток срока плюс целые месяцы по новому лимиту."""
    target = current + extra
    if (
        not 1 <= current <= CUSTOM_MAX_DEVICES
        or not 1 <= target <= CUSTOM_MAX_DEVICES
        or not 0 <= months <= current_max_months(now)
        or extra < 0
    ):
        return None
    if extra == 0 and months == 0:
        return None
    rubles, stars = 0, 0
    if extra > 0:
        device_part = _device_addon_tariff(current, target, days, custom_prices, now=now)
        if not device_part:
            return None
        rubles += device_part["rubles"]
        stars += device_part["stars"]
    if months > 0:
        time_part = _time_addon_tariff(target, months, custom_prices, now=now)
        if not time_part:
            return None
        rubles += time_part["rubles"]
        stars += time_part["stars"]
    return {
        "name": tariff_name_for_devices(target), "devices": target, "months": months,
        "rubles": max(20, rubles) if rubles > 0 else 0, "stars": stars,
        "device_limit": target, "preserve_expiry": months == 0, "kind": "upgrade",
    }


def _proxy_only_tariff(addon: dict) -> dict:
    """Тариф без устройств: оплачивает только квоту Telegram-прокси."""
    return {
        "name": "deytt./mt",
        "devices": 0,
        "months": addon["months"],
        "rubles": addon["rubles"],
        "stars": addon["stars"],
        "kind": "proxy_only",
        "device_limit": 0,
    }


def custom_purchase_code(
    devices: int, months: int, proxy_gb: int = 0, awg_extra_gb: int = 0, *,
    now: datetime | None = None,
) -> str | None:
    """Собирает серверно проверяемый код единого custom-конструктора."""
    devices, months, proxy_gb, awg_extra_gb = (
        int(devices), int(months), int(proxy_gb), int(awg_extra_gb)
    )
    if not 0 <= devices <= CUSTOM_MAX_DEVICES or not 1 <= months <= current_max_months(now):
        return None
    if devices == 0 and proxy_gb <= 0:
        return None
    if proxy_gb < 0 or proxy_gb > 200 or proxy_gb % 10:
        return None
    if awg_extra_gb < 0 or awg_extra_gb > 200 or awg_extra_gb % 10:
        return None
    base = f"custom_{devices}_{months}"
    return base + encode_awg_addon(awg_extra_gb, months) + (
        encode_proxy_addon(proxy_gb, months) if proxy_gb else ""
    )


def custom_purchase(devices: int, months: int, proxy_gb: int = 0) -> dict | None:
    code = custom_purchase_code(devices, months, proxy_gb)
    return resolve_purchase(code) if code else None


def _tariff(
    code: str, tariffs: dict | None = None, custom_prices: dict | None = None, *,
    first_month_eligible: bool = True, now: datetime | None = None,
) -> dict | None:
    tariffs = tariffs or TARIFFS
    custom_prices = custom_prices or CUSTOM_TARIFFS_BY_DEVICES
    preset = tariffs.get(code)
    if preset:
        if is_renewal_pricing_active(now) and not first_month_eligible and code in RENEWAL_PRESET_TARIFFS:
            renewal = RENEWAL_PRESET_TARIFFS[code]
            return {**preset, "rubles": renewal.price_rub, "stars": renewal.price_stars}
        return preset
    tariff = _custom_tariff(code, custom_prices, first_month_eligible=first_month_eligible, now=now)
    if tariff:
        return tariff
    parts = code.split("_")
    if len(parts) == 6 and parts[:2] == ["custom", "upgrade"]:
        try:
            current, target, days, months = (int(part) for part in parts[2:6])
        except ValueError:
            return None
        return _upgrade_tariff(current, target - current, days, months, custom_prices, now=now)
    if len(parts) == 6 and parts[:3] == ["custom", "add", "devices"]:
        try:
            return _device_addon_tariff(
                int(parts[3]), int(parts[4]), int(parts[5]), custom_prices, now=now,
            )
        except ValueError:
            return None
    if len(parts) == 5 and parts[:3] == ["custom", "add", "time"]:
        try:
            return _time_addon_tariff(int(parts[3]), int(parts[4]), custom_prices, now=now)
        except ValueError:
            return None
    return None


def purchase_display_name(purchase: dict) -> str:
    """Имя для платежей: MT-only или базовый тариф со звездой при прокси."""
    tariff = purchase["tariff"]
    if tariff.get("kind") == "proxy_only":
        return "deytt./mt"
    devices = tariff.get("device_limit")
    if devices is None:
        devices = tariff.get("devices")
    name = (
        tariff_name_for_devices(devices)
        if type(devices) is int and 1 <= devices <= CUSTOM_MAX_DEVICES
        else str(tariff.get("name") or "deytt./custom")
    )
    if (purchase.get("proxy_addon") or purchase.get("awg_addon")) and not name.endswith("*"):
        name += "*"
    return name


def _subscription_code(code: str, tariff: dict) -> str:
    if tariff.get("kind") in {"devices", "time", "upgrade"}:
        return f"custom_{tariff['device_limit']}_1"
    return code


def _price_tables(
    price_catalog: dict | None, tariffs: dict | None = None,
    custom_prices: dict | None = None,
) -> tuple[dict, dict] | None:
    if price_catalog is None:
        return (
            tariffs if tariffs is not None else TARIFFS,
            custom_prices if custom_prices is not None else CUSTOM_TARIFFS_BY_DEVICES,
        )
    if (
        not isinstance(price_catalog, dict)
        or set(price_catalog) != {"presets", "custom"}
        or not isinstance(price_catalog["presets"], dict)
        or set(price_catalog["presets"]) != set(TARIFFS)
        or not isinstance(price_catalog["custom"], dict)
        or set(price_catalog["custom"]) != {
            str(i) for i in range(1, CUSTOM_MAX_DEVICES + 1)
        }
    ):
        return None
    try:
        all_prices = list(price_catalog["presets"].values()) + list(price_catalog["custom"].values())
        for prices in all_prices:
            if (
                not isinstance(prices, dict)
                or set(prices) != {"rubles", "stars"}
                or any(
                    type(prices[currency]) is not int
                    or not 1 <= prices[currency] <= 1_000_000
                    for currency in ("rubles", "stars")
                )
            ):
                return None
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
    for devices, code in PRESET_BY_DEVICES.items():
        if any(
            custom_prices[devices][currency] != tariffs[code][currency]
            for currency in ("rubles", "stars")
        ):
            return None
    for currency in ("rubles", "stars"):
        amounts = [
            custom_prices[devices][currency]
            for devices in range(1, CUSTOM_MAX_DEVICES + 1)
        ]
        if amounts != sorted(amounts):
            return None
    return tariffs, custom_prices


def resolve_purchase(
    code: str, price_catalog: dict | None = None, *,
    tariffs: dict | None = None, custom_prices: dict | None = None,
    first_month_eligible: bool = True, now: datetime | None = None,
) -> dict | None:
    """Разобрать код покупки: база + AWG-квота + опциональный прокси-аддон.

    Коды с аддоном приходят как 'pro-px100x3' / 'custom_3_6-px50x12'
    (см. tariff_catalog.encode_proxy_addon). Возвращает None, если база
    не_resolвится или аддон синтаксически битый — вызывающая сторона
    покажет «оплата недоступна». В бд подписок уходит чистый base_code,
    сумма к оплате — общая (база + аддон).
    """
    try:
        base_code, proxy_addon, awg_addon = split_purchase_addons(code)
    except ValueError:
        return None
    tables = _price_tables(price_catalog, tariffs, custom_prices)
    if tables is None:
        return None
    tariffs, custom_prices = tables
    if base_code == "proxy_only":
        if not proxy_addon or awg_addon:
            return None
        tariff = _proxy_only_tariff(proxy_addon)
        return {
            "tariff": tariff,
            "base_code": base_code,
            "proxy_addon": proxy_addon,
            "awg_addon": None,
        }
    if base_code.startswith("custom_0_"):
        if not proxy_addon or awg_addon:
            return None
        try:
            custom_months = int(base_code.split("_")[2])
        except (IndexError, ValueError):
            return None
        if custom_months != proxy_addon["months"]:
            return None
        tariff = _proxy_only_tariff(proxy_addon)
        tariff["name"] = "deytt./mt"
        return {
            "tariff": tariff,
            "base_code": base_code,
            "proxy_addon": proxy_addon,
            "awg_addon": None,
        }
    tariff = _tariff(
        base_code, tariffs, custom_prices,
        first_month_eligible=first_month_eligible, now=now,
    )
    if not tariff:
        return None
    if (proxy_addon or awg_addon) and tariff.get("kind"):
        # аддон продаётся только поверх базовой подписки; чужая склейка
        # кода (докупка устройств + прокси) не должна проходить сверку сумм
        return None
    if not proxy_addon and not awg_addon:
        total = dict(tariff)
        total["awg_quota_gb"] = AWG_BASE_GB
        return {
            "tariff": total, "base_code": base_code,
            "proxy_addon": None, "awg_addon": None,
        }
    total = dict(tariff)  # TARIFFS — общие словари, не мутируем
    if proxy_addon:
        total["rubles"] += proxy_addon["rubles"]
        total["stars"] += proxy_addon["stars"]
    if awg_addon:
        total["rubles"] += awg_addon["rubles"]
        total["stars"] += awg_addon["stars"]
    total["awg_quota_gb"] = AWG_BASE_GB + (awg_addon["gb"] if awg_addon else 0)
    total["proxy_addon"] = proxy_addon
    total["awg_addon"] = awg_addon
    return {
        "tariff": total, "base_code": base_code,
        "proxy_addon": proxy_addon, "awg_addon": awg_addon,
    }


async def _fetch_user_for_validation(tg_id: int) -> dict | None:
    from database import Database
    from _database.users import UsersMixin

    if (
        Database._pool is None
        and getattr(Database.get_user, "__func__", None) is getattr(UsersMixin.get_user, "__func__", None)
    ):
        return None
    return await Database.get_user(tg_id)


async def _validate_user_addon_purchase(
    base_code: str, tariff: dict, tg_id: int, user: dict | None = None,
) -> bool:
    kind = tariff.get("kind")
    if kind not in {"devices", "time", "upgrade"}:
        # Security B4: Для базовых тарифов проверяем совместимость с активной подпиской.
        # Если у пользователя уже есть активная подписка с другим числом устройств,
        # покупка нового базового тарифа с иным числом устройств запрещена.
        if user is None:
            user = await _fetch_user_for_validation(tg_id)
        if user and user.get("blocked_at") is not None:
            return False
        if user and user.get("access_type") == "premium" and user.get("blocked_at") is None:
            expires_at = user.get("subscription_expires_at")
            if expires_at is not None:
                now = datetime.now(timezone.utc) if getattr(expires_at, "tzinfo", None) else datetime.utcnow()
                if expires_at > now:
                    actual_current = subscription_device_limit(user, TARIFFS)
                    requested_devices = tariff.get("device_limit", tariff.get("devices"))
                    if requested_devices is not None and actual_current is not None and requested_devices != actual_current:
                        return False
        return True
    if user is None:
        user = await _fetch_user_for_validation(tg_id)
    if (
        not user
        or user.get("blocked_at") is not None
        or user.get("access_type") != "premium"
    ):
        return False
    expires_at = user.get("subscription_expires_at")
    now = datetime.utcnow()
    if expires_at is None or expires_at <= now:
        return False
    actual_current = subscription_device_limit(user, TARIFFS)
    if actual_current is None or not (1 <= actual_current <= CUSTOM_MAX_DEVICES):
        return False
    if kind == "time":
        return tariff.get("device_limit") == actual_current

    actual_days = max(1, ceil((expires_at - now).total_seconds() / 86400))
    parts = base_code.split("_")
    try:
        if kind == "devices":
            current, days = int(parts[3]), int(parts[5])
        else:
            current, days = int(parts[2]), int(parts[4])
    except (IndexError, ValueError):
        return False
    if current != actual_current:
        return False
    return max(1, actual_days - 1) <= days <= actual_days + 1


async def _is_first_month_eligible(tg_id: int, user: dict | None = None) -> bool:
    """New users get first-month prices; active or previously paid users pay renewal rates."""
    if user and user.get("access_type") == "premium" and user.get("blocked_at") is None:
        expires_at = user.get("subscription_expires_at")
        if expires_at is not None:
            now = datetime.now(timezone.utc) if getattr(expires_at, "tzinfo", None) else datetime.utcnow()
            if expires_at > now:
                return False
    from database import Database
    from _database.subscriptions import SubscriptionsMixin

    if (
        Database._pool is None
        and getattr(Database.has_paid_subscription, "__func__", None)
        is getattr(SubscriptionsMixin.has_paid_subscription, "__func__", None)
    ):
        return True
    return not bool(await Database.has_paid_subscription(tg_id))


async def resolve_user_purchase(
    code: str, tg_id: int, *, user: dict | None = None,
    use_current_catalog: bool = True, now: datetime | None = None,
) -> dict | None:
    """Resolve a purchase with the user's currently active promo discount."""
    from database import Database

    price_catalog = None
    if use_current_catalog and Database._pool is not None:
        price_catalog = await Database.get_tariff_price_catalog()
        if price_catalog is None:
            return None
    first_month_eligible = await _is_first_month_eligible(tg_id, user=user)
    purchase = resolve_purchase(
        code, price_catalog, first_month_eligible=first_month_eligible, now=now,
    )
    if not purchase:
        return None
    if not await _validate_user_addon_purchase(
        purchase["base_code"], purchase["tariff"], tg_id, user=user,
    ):
        return None
    percent = await active_promo_discount_percent(tg_id)
    if percent:
        tariff = dict(purchase["tariff"])
        tariff["original_rubles"] = tariff["rubles"]
        tariff["original_stars"] = tariff["stars"]
        tariff["rubles"] = max(1, round(tariff["rubles"] * (100 - percent) / 100))
        tariff["stars"] = max(1, round(tariff["stars"] * (100 - percent) / 100))
        tariff["discount_percent"] = percent
        purchase["tariff"] = tariff
    return purchase


async def resolve_checkout_reference(
    reference: str, tg_id: int, provider: str,
) -> tuple[str, dict, str | None] | None:
    """Resolve a frozen quote, while retaining compatibility with old invoice payloads."""
    from database import Database

    if reference.startswith("q:"):
        quote_id = reference[2:]
        quote = await Database.get_checkout_quote(quote_id, tg_id, provider)
        if not quote:
            return None
        return quote["purchase_code"], quote["purchase"], quote_id
    purchase = resolve_purchase(
        reference, tariffs=_LEGACY_TARIFFS, custom_prices=_LEGACY_CUSTOM_PRICES,
    )
    if not purchase or not await _validate_user_addon_purchase(
        purchase["base_code"], purchase["tariff"], tg_id,
    ):
        return None
    percent = await active_promo_discount_percent(tg_id)
    if percent:
        tariff = dict(purchase["tariff"])
        tariff.update(
            original_rubles=tariff["rubles"],
            original_stars=tariff["stars"],
            rubles=max(1, round(tariff["rubles"] * (100 - percent) / 100)),
            stars=max(1, round(tariff["stars"] * (100 - percent) / 100)),
            discount_percent=percent,
        )
        purchase["tariff"] = tariff
    return (reference, purchase, None) if purchase else None


async def current_tariffs(tg_id: int | None = None, *, now: datetime | None = None) -> dict:
    """Return tariff metadata overlaid with the shared catalog's active prices."""
    from database import Database

    base = TARIFFS
    if Database._pool is not None:
        tables = _price_tables(await Database.get_tariff_price_catalog())
        if tables:
            base = tables[0]
    if is_renewal_pricing_active(now) and tg_id is not None and not await _is_first_month_eligible(tg_id):
        return {
            code: {
                **tariff,
                "rubles": RENEWAL_PRESET_TARIFFS[code].price_rub,
                "stars": RENEWAL_PRESET_TARIFFS[code].price_stars,
            }
            for code, tariff in base.items()
        }
    return base


async def active_promo_discount_percent(tg_id: int) -> int:
    """Return the current purchase discount, if it has not expired."""
    from database import Database

    if not Database._pool:
        return 0
    async with Database._pool.acquire() as conn:
        percent = await conn.fetchval(
            "SELECT promo_discount_percent FROM tg_users WHERE tg_id=$1 "
            "AND promo_discount_expires_at > NOW()", tg_id,
        )
    return max(0, min(90, int(percent or 0)))


def discounted_price_line(
    tariff: dict, *, stars: bool = False, html: bool = True,
) -> str:
    """Format original and payable prices for HTML message bodies."""
    percent = int(tariff.get("discount_percent") or 0)
    if not percent:
        return f"{tariff['stars' if stars else 'rubles']} {'⭐' if stars else '₽'}"
    original = tariff.get("original_stars" if stars else "original_rubles")
    payable = tariff["stars" if stars else "rubles"]
    currency = "⭐" if stars else "₽"
    if not html:
        return f"{original} {currency} → {payable} {currency}"
    return f"<s>{original} {currency}</s> → <b>{payable} {currency}</b>"


def promo_discount_details(tariff: dict, lang: str, *, html: bool = True) -> str:
    """Return a localized original-to-payable price line for both currencies."""
    from locales import t

    if not tariff.get("discount_percent"):
        return ""
    return t(
        lang, "promo_discount_details",
        percent=tariff["discount_percent"],
        rubles_line=discounted_price_line(tariff, html=html),
        stars_line=discounted_price_line(tariff, stars=True, html=html),
    )


def awg_grant_months(tariff: dict) -> int | None:
    if tariff.get("kind") in (None, "time", "upgrade") and tariff["months"] > 0:
        return tariff["months"]
    return None


async def _record_purchase(record, tg_id: int, charge_id: str, code: str,
                           amount: int, tariff: dict,
                           operation_id: str | None = None,
                           paid_amount: Decimal | int | None = None,
                           currency: str | None = None,
                           checkout_quote_id: str | None = None) -> bool:
    kwargs = {
        "device_limit": tariff.get("device_limit", tariff["devices"]),
        "preserve_expiry": tariff.get("preserve_expiry", False),
    }
    if tariff.get("kind") == "upgrade" and tariff["months"] > 0:
        _, _, current, target, days, _ = code.split("_")
        if int(current) < int(target):
            kwargs["device_upgrade"] = (int(current), int(days))
    if operation_id:
        addon = tariff.get("proxy_addon") or {}
        kwargs.update(
            operation_id=operation_id,
            grant_awg_months=awg_grant_months(tariff),
            grant_awg_quota_gb=tariff.get("awg_quota_gb"),
            grant_proxy_months=addon.get("months"),
            grant_proxy_quota_gb=addon.get("gb"),
        )
    if paid_amount is not None:
        kwargs["paid_amount"] = paid_amount
    if currency is not None:
        kwargs["currency"] = currency
    if checkout_quote_id is not None:
        kwargs["checkout_quote_id"] = checkout_quote_id
    return await record(
        tg_id, charge_id, _subscription_code(code, tariff), amount, tariff["months"], **kwargs,
    )


def _stars_payment_matches(tariff: dict | None, currency: str, amount: int) -> bool:
    """Проверяет платёжные реквизиты до подтверждения и перед начислением."""
    return bool(tariff and currency == "XTR" and amount == tariff["stars"])
