"""Управление ключами по протоколам (Happ, AmneziaWG, deytt./connect)."""

import html
import json

from utils.key_operations import owner_key_operation


async def manage_connect(callback, *, deps):
    """Показывает информацию и ссылки для скачивания deytt./connect."""
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await deps._get_user_lang(tg_id)
    if not await deps._require_main_key_subscription(callback, lang):
        return
    text = (
        f"{deps.t(lang, 'keys_manage_title', protocol='deytt./connect')}\n\n"
        f"<b>deytt./connect</b> — официальное приложение для Android и Windows с автоматическим выбором лучшего маршрута, защитой от сбоев и минимальной задержкой.\n\n"
        f"<b>как подключиться:</b>\n"
        f"1. установите приложение для Android или Windows\n"
        f"2. откройте приложение и нажмите <b>«войти через telegram»</b>\n"
        f"3. выберите нужный маршрут или оставьте <b>автоподбор</b> и включите соединение\n\n"
        f"<i>приложение автоматически загрузит все ваши серверы и ключи</i>"
    )
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        text,
        reply_markup=deps.keys_manage_connect_kb(lang=lang),
        parse_mode="HTML",
        banner_name="keys",
    )


async def manage_hysteria(callback, *, deps):
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await deps._get_user_lang(tg_id)
    if not await deps._require_main_key_subscription(callback, lang):
        return
    client = await deps.Database.get_client_by_type(tg_id, "hysteria")
    hysteria_url = ""
    if client and client.get("config"):
        try:
            data = json.loads(client["config"])
            hysteria_url = deps._normalize_hysteria_url(data.get("hysteria_sub_url", ""))
        except (json.JSONDecodeError, TypeError):
            pass
    if not hysteria_url:
        sub_token = await deps.Database.get_sub_token(tg_id)
        if sub_token:
            hysteria_url = deps._generate_hysteria_url(sub_token)
    text = (
        f"{deps.t(lang, 'happ_manage_text')}\n\n"
        f"{deps.t(lang, 'happ_key_line', link=html.escape(hysteria_url))}"
    ) if hysteria_url else (
        f"{deps.t(lang, 'keys_manage_title', protocol='happ')}\n\n"
        f"⚠️ {deps.t(lang, 'keys_not_found')}"
    )
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        text,
        reply_markup=deps.keys_manage_hysteria_kb(hysteria_url, lang),
        parse_mode="HTML",
        banner_name="happ",
    )


async def manage_awg(callback, *, deps):
    """Open or create the user's universal AmneziaWG 1.5 server picker."""
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await deps._get_user_lang(tg_id)
    if not await deps._require_main_key_subscription(callback, lang):
        return
    username = callback.from_user.username or "user"
    try:
        clients = [
            client for client in await deps.Database.get_user_clients(tg_id)
            if client.get("type") == "wireguard" and client.get("config")
        ]
        if not clients:
            await deps.MessageManager.send_or_edit(
                callback.bot,
                callback.message.chat.id,
                deps.t(lang, "keys_generating_step1"),
                banner_name="amneziawg",
            )
            await deps._ensure_awg15_config(tg_id, username=username)
            clients = [
                client for client in await deps.Database.get_user_clients(tg_id)
                if client.get("type") == "wireguard" and client.get("config")
            ]
        if not clients:
            raise RuntimeError("AWG 1.5 client was not stored")
        sub_token = await deps.Database.get_sub_token(tg_id)
        if not sub_token:
            sub_token = await deps.Database.regenerate_sub_token(tg_id)
        description = await deps._subscription_display_name(tg_id)
        all_url, server_links = await deps._amnezia_import_links(
            tg_id, sub_token, description, client_type="wireguard", version="15"
        ) if sub_token else ("", [])
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            deps.t(lang, "keys_manage_title", protocol="amneziawg 1.5"),
            reply_markup=deps.keys_manage_awg_kb(
                lang=lang, all_url=all_url, server_links=server_links
            ),
            parse_mode="HTML",
            banner_name="amneziawg",
        )
    except Exception as exc:
        deps.logger.error("[KEYS] Ошибка генерации AWG 1.5: %s", exc, exc_info=True)
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            f"{deps.t(lang, 'keys_error')}\n\n{deps.t(lang, 'keys_error_retry')}",
            reply_markup=deps.retry_or_back_kb(lang),
            banner_name="amneziawg",
        )


async def manage_awg31(callback, *, deps):
    """Open or create the user's AmneziaWG 3.1 server picker."""
    lang = await deps._get_user_lang(callback.from_user.id)
    if not deps.AWG31_BETA_ENABLED:
        await callback.answer(deps.t(lang, "awg31_beta_unavailable"), show_alert=True)
        return
    await callback.answer()
    tg_id = callback.from_user.id
    if not await deps._require_main_key_subscription(callback, lang):
        return
    username = callback.from_user.username or "user"
    try:
        async with owner_key_operation(tg_id):
            if not await deps._require_main_key_subscription(callback, lang):
                return
            if not deps.AWG31_BETA_ENABLED or not deps.AWG31_SERVERS:
                raise RuntimeError("AmneziaWG 3.1 is unavailable")
            clients = [
                client for client in await deps.Database.get_user_clients(tg_id)
                if client.get("type") == "wireguard31" and client.get("config")
            ]
            if not clients:
                await deps.MessageManager.send_or_edit(
                    callback.bot,
                    callback.message.chat.id,
                    deps.t(lang, "keys_generating_step1"),
                    banner_name="amneziawg",
                )
                await deps._ensure_awg31_configs(tg_id, username=username)
                clients = [
                    client for client in await deps.Database.get_user_clients(tg_id)
                    if client.get("type") == "wireguard31" and client.get("config")
                ]
            if not clients:
                raise RuntimeError("AWG 3.1 client was not stored")
            sub_token = await deps.Database.get_sub_token(tg_id)
            if not sub_token:
                sub_token = await deps.Database.regenerate_sub_token(tg_id)
            description = await deps._subscription_display_name(tg_id)
            all_url, server_links = await deps._amnezia_import_links(
                tg_id, sub_token, description, client_type="wireguard31", version="31"
            ) if sub_token else ("", [])
            await deps.MessageManager.send_or_edit(
                callback.bot,
                callback.message.chat.id,
                deps.t(lang, "keys_manage_title", protocol="amneziawg"),
                reply_markup=deps.keys_manage_awg31_kb(
                    lang=lang, all_url=all_url, server_links=server_links
                ),
                parse_mode="HTML",
                banner_name="amneziawg",
            )
    except Exception as exc:
        deps.logger.error("[KEYS] Ошибка генерации AWG 3.1: %s", exc, exc_info=True)
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            f"{deps.t(lang, 'keys_error')}\n\n{deps.t(lang, 'keys_error_retry')}",
            reply_markup=deps.retry_or_back_kb(lang),
            banner_name="amneziawg",
        )
