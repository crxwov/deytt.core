"""Pure promo reward validation shared by the admin route."""

from app.tariff_catalog import PRESET_TARIFFS

PROMO_TARIFFS = {code: tariff.name for code, tariff in PRESET_TARIFFS.items()}


def normalize_promo_reward(reward_type, reward_value=None, reward_tariff_code=None,
                           discount_percent=None):
    reward_type = str(reward_type or "").strip().lower()
    if reward_type == "months":
        try:
            value = int(1 if reward_value in (None, "") else reward_value)
        except (TypeError, ValueError) as exc:
            raise ValueError("неверный срок доступа") from exc
        if not 1 <= value <= 60:
            raise ValueError("срок должен быть от 1 до 60 месяцев")
        return {"reward_type": "months", "reward_value": value, "reward_tariff_code": None}
    if reward_type == "days":
        try:
            value = int(1 if reward_value in (None, "") else reward_value)
        except (TypeError, ValueError) as exc:
            raise ValueError("неверный срок доступа") from exc
        if not 1 <= value <= 365:
            raise ValueError("срок должен быть от 1 до 365 дней")
        return {"reward_type": "days", "reward_value": value, "reward_tariff_code": None}
    if reward_type == "unlimited":
        return {"reward_type": "unlimited", "reward_value": None, "reward_tariff_code": None}
    if reward_type == "tariff":
        code = str(reward_tariff_code or "").strip().lower()
        if code not in PROMO_TARIFFS:
            raise ValueError("неверный тариф")
        return {"reward_type": "tariff", "reward_value": None, "reward_tariff_code": code}
    if reward_type == "trial_discount":
        try:
            days = int(14 if reward_value in (None, "") else reward_value)
            percent = int(discount_percent)
        except (TypeError, ValueError) as exc:
            raise ValueError("укажите срок пробного доступа и скидку") from exc
        code = str(reward_tariff_code or "").strip().lower()
        if days != 14 or code != "ultra":
            raise ValueError("пробный доступ с безлимитными прокси сейчас доступен только как Ultra на 14 дней")
        if not 1 <= percent <= 90:
            raise ValueError("скидка должна быть от 1 до 90%")
        if code not in PROMO_TARIFFS:
            raise ValueError("неверный тариф")
        return {"reward_type": "trial_discount", "reward_value": days,
                "reward_tariff_code": code, "discount_percent": percent}
    if reward_type == "discount":
        try:
            percent = int(discount_percent)
        except (TypeError, ValueError) as exc:
            raise ValueError("укажите размер скидки") from exc
        if not 1 <= percent <= 90:
            raise ValueError("скидка должна быть от 1 до 90%")
        return {"reward_type": "discount", "reward_value": None,
                "reward_tariff_code": None, "discount_percent": percent}
    raise ValueError("неверный тип награды")
