"""Pure tariff/pricing rules for deytt.

This module intentionally has no database, Telegram or payment dependencies.
It is safe to unit-test independently before integrating it into live flows.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
import re
from decimal import ROUND_CEILING, Decimal
from typing import Any

STARS_PER_RUB = Decimal("1.36")
CUSTOM_MIN_DEVICES = 1
CUSTOM_MAX_DEVICES = 30

CUSTOM_ALLOWED_MONTHS = tuple(range(1, 37))

PRESET_ORDER = ("start", "plus", "pro", "family", "max", "ultra")


@dataclass(frozen=True)
class Tariff:
    code: str
    name: str
    devices: int
    traffic_gb: int | None
    months: int
    price_rub: int
    price_stars: int

    @property
    def unlimited_traffic(self) -> bool:
        return self.traffic_gb is None

    def to_snapshot(self) -> dict:
        """Return immutable purchase parameters suitable for DB persistence."""
        return asdict(self)


@dataclass(frozen=True)
class CustomTariff:
    devices: int
    traffic_gb: int | None
    months: int
    monthly_price_rub: int
    subtotal_rub: int
    discount_percent: int
    total_price_rub: int
    price_stars: int

    @property
    def unlimited_traffic(self) -> bool:
        return self.traffic_gb is None

    def to_snapshot(self) -> dict:
        return asdict(self)


def rub_to_stars(price_rub: int | Decimal) -> int:
    """Convert RUB to Telegram Stars, always rounding upward."""
    value = Decimal(str(price_rub))

    if value < 0:
        raise ValueError("price_rub must not be negative")

    return int(
        (value * STARS_PER_RUB).to_integral_value(
            rounding=ROUND_CEILING
        )
    )


def increase_price_by_20_percent(price: int) -> int:
    """Raise an integer price by 20%, rounding upward to a payable unit."""
    return int(
        (Decimal(price) * Decimal("1.2")).to_integral_value(
            rounding=ROUND_CEILING
        )
    )


_PRESET_DATA = {
    "start": {
        "name": "deytt./start",
        "devices": 1,
        "traffic_gb": None,
        "months": 1,
        "price_rub": 59,
    },
    "plus": {
        "name": "deytt./plus",
        "devices": 3,
        "traffic_gb": None,
        "months": 1,
        "price_rub": 109,
    },
    "pro": {
        "name": "deytt./pro",
        "devices": 5,
        "traffic_gb": None,
        "months": 1,
        "price_rub": 179,
    },
    "family": {
        "name": "deytt./family",
        "devices": 10,
        "traffic_gb": None,
        "months": 1,
        "price_rub": 299,
    },
    "max": {
        "name": "deytt./max",
        "devices": 20,
        "traffic_gb": None,
        "months": 1,
        "price_rub": 499,
    },
    "ultra": {
        "name": "deytt./ultra",
        "devices": 30,
        "traffic_gb": None,
        "months": 1,
        "price_rub": 699,
    },
}


PRESET_TARIFFS = {
    code: Tariff(
        code=code,
        name=data["name"],
        devices=data["devices"],
        traffic_gb=data["traffic_gb"],
        months=data["months"],
        price_rub=data["price_rub"],
        price_stars=rub_to_stars(data["price_rub"]),
    )
    for code, data in _PRESET_DATA.items()
}

PRESET_BY_DEVICES = {tariff.devices: code for code, tariff in PRESET_TARIFFS.items()}

# Interpolate between the same anchors used by preset purchases and the editor.
CUSTOM_DEVICE_PRICES = {}
for _lower, _upper in zip(tuple(PRESET_TARIFFS.values()), tuple(PRESET_TARIFFS.values())[1:]):
    for _devices in range(_lower.devices, _upper.devices + 1):
        _span = _upper.devices - _lower.devices
        _price = _lower.price_rub + (
            (_devices - _lower.devices) * (_upper.price_rub - _lower.price_rub) + _span - 1
        ) // _span
        CUSTOM_DEVICE_PRICES[_devices] = {"rubles": _price, "stars": rub_to_stars(_price)}


def tariff_code_for_devices(devices: int) -> str:
    if type(devices) is not int or not CUSTOM_MIN_DEVICES <= devices <= CUSTOM_MAX_DEVICES:
        raise ValueError(f"devices must be an integer between 1 and {CUSTOM_MAX_DEVICES}")
    return PRESET_BY_DEVICES.get(devices, "custom")


def tariff_name_for_devices(devices: int) -> str:
    return f"deytt./{tariff_code_for_devices(devices)}"


def resolve_subscription_device_limit(
    user: Mapping[str, Any], tariffs: Mapping | None = None,
) -> int | None:
    if user.get("subscription_unlimited_devices"):
        return None
    code = str(user.get("subscription_tariff_code") or "")
    limit = user.get("subscription_device_limit")
    if type(limit) is int and 0 <= limit <= CUSTOM_MAX_DEVICES:
        return limit
    if code.startswith(("proxy_only", "custom_0_")):
        return 0
    # Old ultra rows without a snapshot bought ten devices, never the new thirty.
    if code == "ultra":
        return 10
    preset = (tariffs or PRESET_TARIFFS).get(code)
    if preset:
        return int(preset["devices"] if isinstance(preset, Mapping) else preset.devices)
    parts = code.split("_")
    if len(parts) == 3 and parts[0] == "custom":
        try:
            return max(1, min(int(parts[1]), CUSTOM_MAX_DEVICES))
        except ValueError:
            pass
    return 1 if user.get("subscription_expires_at") is not None else None


def resolve_effective_device_limit(
    user: Mapping[str, Any], tariffs: Mapping | None = None,
) -> int | None:
    """Resolve the device allowance, including slots excluded from billing."""
    paid = resolve_subscription_device_limit(user, tariffs)
    if paid:
        return paid + (user.get("subscription_bonus_devices") or 0)
    return paid


def resolve_subscription_tariff_code(user: Mapping[str, Any], tariffs: Mapping | None = None) -> str:
    devices = resolve_subscription_device_limit(user, tariffs)
    if devices is None:
        return "ultra"
    return "proxy_only" if devices == 0 else tariff_code_for_devices(devices)


def resolve_subscription_tariff_name(user: Mapping[str, Any], tariffs: Mapping | None = None) -> str:
    code = resolve_subscription_tariff_code(user, tariffs)
    return "deytt./mt" if code == "proxy_only" else f"deytt./{code}"


def get_preset_tariff(code: str) -> Tariff:
    normalized = (code or "").strip().lower()

    try:
        return PRESET_TARIFFS[normalized]
    except KeyError as exc:
        raise ValueError(f"unknown tariff code: {code!r}") from exc


def list_preset_tariffs() -> tuple[Tariff, ...]:
    return tuple(
        PRESET_TARIFFS[code]
        for code in PRESET_ORDER
    )


def subscription_snapshot(tariff_code: str) -> dict:
    """Return the immutable time/device entitlement for a preset tariff."""
    tariff = get_preset_tariff(tariff_code)
    return {
        "tariff_code": tariff.code,
        "device_limit": tariff.devices,
        "traffic_limit_bytes": None,
        "traffic_used_bytes": 0,
        "months": tariff.months,
        "price_rub": tariff.price_rub,
        "price_stars": tariff.price_stars,
    }


def _validate_custom(
    *,
    devices: int,
    traffic_gb: int | None,
    months: int,
) -> None:
    if not isinstance(devices, int) or isinstance(devices, bool):
        raise ValueError("devices must be an integer")

    if not CUSTOM_MIN_DEVICES <= devices <= CUSTOM_MAX_DEVICES:
        raise ValueError(
            f"devices must be between "
            f"{CUSTOM_MIN_DEVICES} and {CUSTOM_MAX_DEVICES}"
        )

    if months not in CUSTOM_ALLOWED_MONTHS:
        raise ValueError(
            f"months must be one of {CUSTOM_ALLOWED_MONTHS}"
        )

def calculate_custom_tariff(
    *,
    devices: int,
    traffic_gb: int | None,
    months: int,
) -> CustomTariff:
    """Calculate a custom tariff from devices and duration.

    ``traffic_gb`` remains an accepted compatibility argument for old callers,
    but traffic is no longer priced or limited.
    """
    _validate_custom(
        devices=devices,
        traffic_gb=traffic_gb,
        months=months,
    )

    monthly = CUSTOM_DEVICE_PRICES[devices]
    monthly_price = monthly["rubles"]
    subtotal = monthly_price * months

    return CustomTariff(
        devices=devices,
        traffic_gb=None,
        months=months,
        monthly_price_rub=monthly_price,
        subtotal_rub=subtotal,
        discount_percent=0,
        total_price_rub=subtotal,
        price_stars=monthly["stars"] * months,
    )


# ── Аддон «Telegram-прокси» ───────────────────────────────────────────────
# Отдельный товар поверх подписки: общая квота трафика на все прокси-узлы.
# Цена до пересмотра: 20 ₽ за каждые 10 ГБ в месяц; текущая цена после
# повышения на 20% — 24 ₽. Срок аддона = сроку подписки.
# План выпускает vpn-admin, бот только продаёт и показывает расход.

PROXY_ADDON_GB_STEP = 10
PROXY_ADDON_BASE_RUB_PER_STEP = 20
PROXY_ADDON_RUB_PER_STEP = increase_price_by_20_percent(
    PROXY_ADDON_BASE_RUB_PER_STEP
)
PROXY_ADDON_GB_MIN = PROXY_ADDON_GB_STEP
PROXY_ADDON_GB_MAX = 200
PROXY_ADDON_MONTHS_MIN = 1
PROXY_ADDON_MONTHS_MAX = 36
_PROXY_ADDON_RE = re.compile(r"-px(\d+)x(\d+)$")

# ── Встроенная квота AmneziaWG ────────────────────────────────────────────
# Каждая базовая подписка получает 30 ГБ на месяц. Дополнительный объём
# продаётся тем же шагом и по той же временной модели, что и MTProto-аддон.
AWG_BASE_GB = 30
AWG_ADDON_GB_STEP = 10
AWG_ADDON_BASE_RUB_PER_STEP = 20
AWG_ADDON_RUB_PER_STEP = increase_price_by_20_percent(
    AWG_ADDON_BASE_RUB_PER_STEP
)
AWG_ADDON_GB_MIN = AWG_ADDON_GB_STEP
AWG_ADDON_GB_MAX = 200
AWG_ADDON_MONTHS_MIN = 1
AWG_ADDON_MONTHS_MAX = 36
_AWG_ADDON_RE = re.compile(r"-awg(\d+)x(\d+)$")


def encode_proxy_addon(gb: int, months: int) -> str:
    """Хвост кода покупки для аддона: '' когда аддона нет."""
    if not gb:
        return ""
    return f"-px{int(gb)}x{int(months)}"  # дефис: safe в payload и orderId


def encode_awg_addon(gb: int, months: int) -> str:
    """Хвост кода для дополнительных ГБ AmneziaWG."""
    if not gb:
        return ""
    return f"-awg{int(gb)}x{int(months)}"


def awg_addon_quote(gb: int, months: int) -> dict:
    """Цена добавочного AWG-объёма без включённых 30 ГБ."""
    gb, months = int(gb), int(months)
    if gb <= 0 or gb % AWG_ADDON_GB_STEP \
            or not AWG_ADDON_GB_MIN <= gb <= AWG_ADDON_GB_MAX:
        raise ValueError(
            f"объём AmneziaWG-аддона: кратен {AWG_ADDON_GB_STEP} ГБ "
            f"в диапазоне {AWG_ADDON_GB_MIN}–{AWG_ADDON_GB_MAX} ГБ"
        )
    if not AWG_ADDON_MONTHS_MIN <= months <= AWG_ADDON_MONTHS_MAX:
        raise ValueError("срок AWG-аддона: 1–36 месяцев")
    quantity = gb // AWG_ADDON_GB_STEP
    base_rubles = quantity * AWG_ADDON_BASE_RUB_PER_STEP * months
    rubles = quantity * AWG_ADDON_RUB_PER_STEP * months
    return {"gb": gb, "months": months, "rubles": rubles,
            "stars": increase_price_by_20_percent(rub_to_stars(base_rubles))}


def split_purchase_addons(code: str) -> tuple[str, dict | None, dict | None]:
    """Разобрать канонический код ``base-awg...-px...`` на аддоны."""
    working = code or ""
    proxy = None
    awg = None
    proxy_match = _PROXY_ADDON_RE.search(working)
    if proxy_match:
        proxy = proxy_addon_quote(
            int(proxy_match.group(1)), int(proxy_match.group(2))
        )
        working = working[:proxy_match.start()]
    awg_match = _AWG_ADDON_RE.search(working)
    if awg_match:
        awg = awg_addon_quote(
            int(awg_match.group(1)), int(awg_match.group(2))
        )
        working = working[:awg_match.start()]
    return working, proxy, awg


def replace_proxy_addon(code: str, gb: int, months: int) -> str:
    """Заменить прокси-аддон, сохранив выбранный AWG-аддон."""
    base, _, awg = split_purchase_addons(code)
    awg_code = encode_awg_addon(awg["gb"], awg["months"]) if awg else ""
    return base + awg_code + encode_proxy_addon(gb, months)


def replace_awg_addon(code: str, gb: int, months: int) -> str:
    """Заменить AWG-аддон, сохранив выбранный прокси-аддон."""
    base, proxy, _ = split_purchase_addons(code)
    return base + encode_awg_addon(gb, months) + (
        encode_proxy_addon(proxy["gb"], proxy["months"]) if proxy else ""
    )


def split_proxy_addon(code: str) -> tuple[str, dict | None]:
    """Разобрать 'pro+px100x3' → ('pro', {'gb':100,'months':3}).

    Бросает ValueError на синтаксически аддоне, но невалидном значении
    (чужой код при оплате — подозрительно, молча игнорировать нельзя).
    """
    base, addon, awg = split_purchase_addons(code)
    if awg:
        base += encode_awg_addon(awg["gb"], awg["months"])
    return base, addon


def proxy_addon_quote(gb: int, months: int) -> dict:
    """Цена аддона: +20 ₽ за каждые 10 ГБ × срок; звёзды — округление вверх."""
    gb, months = int(gb), int(months)
    if gb <= 0 or gb % PROXY_ADDON_GB_STEP \
            or not PROXY_ADDON_GB_MIN <= gb <= PROXY_ADDON_GB_MAX:
        raise ValueError(
            f"объём MTProto-аддона: кратен {PROXY_ADDON_GB_STEP} ГБ "
            f"в диапазоне {PROXY_ADDON_GB_MIN}–{PROXY_ADDON_GB_MAX} ГБ"
        )
    if not PROXY_ADDON_MONTHS_MIN <= months <= PROXY_ADDON_MONTHS_MAX:
        raise ValueError("срок аддона: 1–36 месяцев")
    quantity = gb // PROXY_ADDON_GB_STEP
    base_rubles = quantity * PROXY_ADDON_BASE_RUB_PER_STEP * months
    rubles = quantity * PROXY_ADDON_RUB_PER_STEP * months
    return {"gb": gb, "months": months, "rubles": rubles,
            "stars": increase_price_by_20_percent(rub_to_stars(base_rubles))}
