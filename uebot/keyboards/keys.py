# -*- coding: utf-8 -*-
"""Клавиатуры раздела «мои ключи»: пустой список, создание, управление протоколами."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def keys_empty_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Пустые ключи — предложить создать"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "keys_create"), callback_data="keys_generate")],
        [InlineKeyboardButton(text=t(lang, "keys_manage_connect"), callback_data="keys_manage_connect")],
        [InlineKeyboardButton(text=t(lang, "keys_manage_awg31"), callback_data="keys_manage_awg31")],
        [InlineKeyboardButton(text=t(lang, "keys_manage_proxy"), callback_data="keys_manage_proxy")],
        [InlineKeyboardButton(text=t(lang, "keys_who_connected"), callback_data="keys_who_connected")],
        [InlineKeyboardButton(text=t(lang, "btn_traffic"), callback_data="menu_traffic")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])


def keys_created_kb(
    hysteria_url: str = "", lang: str = "ru"
) -> InlineKeyboardMarkup:
    """Show the currently supported key management options."""
    buttons = [
        [InlineKeyboardButton(text=t(lang, "keys_manage_connect"), callback_data="keys_manage_connect")],
        [InlineKeyboardButton(text=t(lang, "keys_manage_hysteria"), callback_data="keys_manage_hysteria")],
        [InlineKeyboardButton(text=t(lang, "keys_manage_awg"), callback_data="keys_manage_awg")],
        [InlineKeyboardButton(text=t(lang, "keys_manage_awg31"), callback_data="keys_manage_awg31")],
        [InlineKeyboardButton(text=t(lang, "keys_manage_proxy"), callback_data="keys_manage_proxy")],
        [InlineKeyboardButton(text=t(lang, "keys_who_connected"), callback_data="keys_who_connected")],
        [InlineKeyboardButton(text=t(lang, "btn_traffic"), callback_data="menu_traffic")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def keys_manage_connect_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Экран управления и скачивания deytt./connect."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "download_connect_btn"), url="https://deytt.space/connect")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_keys")],
    ])


def _happ_add_url(subscription_url: str, *, auto_open: bool = True) -> str:
    """Build the website launcher URL without appending the route after a query."""
    parsed = urlsplit((subscription_url or "").strip())
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        return ""
    path = parsed.path.rstrip("/")
    if not path.endswith("/add"):
        path += "/add"
    query = [(key, value) for key, value in parse_qsl(parsed.query) if key != "auto_open"]
    if auto_open:
        query.append(("auto_open", "1"))
    return urlunsplit(parsed._replace(path=path, query=urlencode(query)))


def keys_manage_hysteria_kb(hysteria_url: str = "", lang: str = "ru") -> InlineKeyboardMarkup:
    """Manage the Happ subscription."""
    instruction_url = _happ_add_url(hysteria_url, auto_open=False)
    add_url = _happ_add_url(hysteria_url)
    instruction_button = (
        InlineKeyboardButton(text=t(lang, "happ_instruction"), url=instruction_url)
        if instruction_url
        else InlineKeyboardButton(
            text=t(lang, "happ_instruction"), callback_data="instruction_hysteria"
        )
    )
    buttons = [
        [instruction_button],
        [InlineKeyboardButton(
            text=t(lang, "happ_add_configuration"), url=add_url
        )] if add_url else [],
        [InlineKeyboardButton(text=t(lang, "keys_regenerate"), callback_data="keys_reset_hysteria")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_keys")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=[row for row in buttons if row])


def format_device_model_label(device: dict, lang: str = "ru") -> str:
    raw_model = str(device.get("device_model") or "").strip()
    user_agent = str(device.get("user_agent") or "").lower()
    os_name = str(device.get("device_os") or "").strip()

    if raw_model.startswith("./connect · ") or raw_model.startswith("Happ · "):
        return raw_model

    is_connect = "deytt-connect" in user_agent or "connect" in raw_model.lower()

    if is_connect:
        if raw_model and not raw_model.lower().startswith("deytt"):
            return f"./connect · {raw_model}"
        elif raw_model:
            clean = raw_model.replace("deytt./connect", "./connect")
            if clean.startswith("./connect (") and clean.endswith(")"):
                inner = clean[len("./connect ("):-1].strip()
                return f"./connect · {inner}"
            return clean
        elif os_name:
            return f"./connect · {os_name}"
        return "./connect"
    else:
        if raw_model:
            return f"Happ · {raw_model}"
        elif os_name:
            return f"Happ · {os_name}"
        return t(lang, "who_connected_unknown_device")


def device_icon(device: dict) -> str:
    if device.get("blocked_at"):
        return "⛔"
    os_name = str(device.get("device_os") or "").strip().lower()
    if any(k in os_name for k in ("win", "linux", "mac", "osx")):
        return "💻"
    return "📱"


def happ_devices_kb(devices: list[dict], lang: str = "ru") -> InlineKeyboardMarkup:
    """Render owner-scoped device entries as individual navigation buttons."""
    buttons = []
    for device in devices:
        device_id = int(device["id"])
        model = format_device_model_label(device, lang)
        status = t(lang, "happ_device_inactive_short") if device.get("blocked_at") else t(lang, "happ_device_active_short")
        icon = device_icon(device)
        label = f"{icon} {model[:35]} · {status}"
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"happ_device:{device_id}")])
    buttons.append([InlineKeyboardButton(
        text=t(lang, "btn_back"), callback_data="back_keys"
    )])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def happ_device_detail_kb(device_id: int, *, active: bool, lang: str = "ru") -> InlineKeyboardMarkup:
    buttons = []
    if active:
        buttons.append([InlineKeyboardButton(
            text=t(lang, "happ_device_block"),
            callback_data=f"happ_device_block:{device_id}",
        )])
    else:
        buttons.append([InlineKeyboardButton(
            text=t(lang, "happ_device_restore"),
            callback_data=f"happ_device_restore:{device_id}",
        )])
    buttons.append([InlineKeyboardButton(
        text=t(lang, "happ_device_disconnect"),
        callback_data=f"happ_device_disconnect:{device_id}",
    )])
    buttons.append([InlineKeyboardButton(
        text=t(lang, "happ_devices_back"), callback_data="happ_devices_list"
    )])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _amnezia_import_buttons(
    amnezia_url: str = "",
    lang: str = "ru",
    *,
    all_url: str = "",
    server_links: list[dict] | None = None,
) -> list[list[InlineKeyboardButton]]:
    """Render one website launcher; server choices stay on that page."""
    buttons = []
    if all_url:
        buttons.append([
            InlineKeyboardButton(
                text=t(lang, "awg_add_configuration"), url=all_url
            )
        ])
    elif amnezia_url:
        buttons.append([
            InlineKeyboardButton(text=t(lang, "awg_add_configuration"), url=amnezia_url)
        ])
    return buttons


def keys_manage_awg_kb(
    amnezia_url: str = "",
    lang: str = "ru",
    *,
    all_url: str = "",
    server_links: list[dict] | None = None,
) -> InlineKeyboardMarkup:
    """Управление AmneziaWG 1.5 через единственный сайт-лаунчер."""
    buttons = _amnezia_import_buttons(
        amnezia_url, lang, all_url=all_url, server_links=server_links
    ) + [[InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_keys")]]
    return InlineKeyboardMarkup(inline_keyboard=[row for row in buttons if row])


def keys_manage_awg31_kb(
    amnezia_url: str = "",
    lang: str = "ru",
    *,
    all_url: str = "",
    server_links: list[dict] | None = None,
) -> InlineKeyboardMarkup:
    """Открывает сайт управления импортом всех серверов AWG 3.1."""
    buttons = _amnezia_import_buttons(
        amnezia_url, lang, all_url=all_url, server_links=server_links
    ) + [
        [InlineKeyboardButton(text=t(lang, "keys_regenerate"), callback_data="keys_reset_awg31")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_keys")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=[row for row in buttons if row])


def keys_proxy_kb(lang: str = "ru", *, has_plan: bool) -> InlineKeyboardMarkup:
    """Экран прокси: без плана — кнопка «получить», с планом — обновить."""
    rows = [[InlineKeyboardButton(
        text=t(lang, "keys_proxy_get" if not has_plan else "keys_proxy_refresh"),
        callback_data="keys_proxy_grant" if not has_plan else "keys_manage_proxy"),
    ]]
    rows.append([InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_keys")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
