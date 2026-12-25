"""Список и управление зарегистрированными устройствами Happ."""

import html


async def _show_device_list(callback, *, deps, lang: str | None = None) -> None:
    tg_id = callback.from_user.id
    lang = lang or await deps._get_user_lang(tg_id)
    sub_token = await deps.Database.get_sub_token(tg_id)
    if not sub_token:
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            deps.t(lang, "who_connected_unavailable"),
            reply_markup=deps.back_kb("back_keys"),
            banner_name="connected",
        )
        return
    try:
        devices = await deps.Database.get_happ_devices(tg_id)
        if devices:
            text = f"{deps.t(lang, 'who_connected_title')}\n\n{deps.t(lang, 'who_connected_registered_title')}"
            keyboard = deps.happ_devices_kb(devices, lang)
        else:
            text = "\n\n".join((
                deps.t(lang, "who_connected_title"),
                deps.t(lang, "who_connected_registered_none"),
            ))
            keyboard = deps.back_kb("back_keys")
    except Exception as exc:
        deps.logger.error("[KEYS] Ошибка получения подключений: %s", exc, exc_info=True)
        text = deps.t(lang, "who_connected_error")
        keyboard = deps.back_kb("back_keys")
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        text,
        reply_markup=keyboard,
        parse_mode="HTML",
        banner_name="connected",
    )


async def who_connected(callback, *, deps):
    await callback.answer()
    await _show_device_list(callback, deps=deps)


async def show_device(callback, *, deps):
    tg_id = callback.from_user.id
    lang = await deps._get_user_lang(tg_id)
    try:
        device_id = _callback_device_id(callback.data, "happ_device:")
        devices = await deps.Database.get_happ_devices(tg_id)
        device = next((item for item in devices if int(item.get("id") or 0) == device_id), None)
    except (TypeError, ValueError):
        device = None
        device_id = 0
    except Exception as exc:
        deps.logger.error("[KEYS] Ошибка получения устройства: %s", exc, exc_info=True)
        await callback.answer(deps.t(lang, "who_connected_error"), show_alert=True)
        return
    if device is None:
        await callback.answer(deps.t(lang, "happ_device_not_found"), show_alert=True)
        return
    await callback.answer()
    await _show_device_details(callback, device, deps=deps, lang=lang)


async def block_device(callback, *, deps):
    tg_id = callback.from_user.id
    lang = await deps._get_user_lang(tg_id)
    try:
        prefix = "happ_device_block:" if callback.data.startswith("happ_device_block:") else "happ_device_deactivate:"
        device_id = _callback_device_id(callback.data, prefix)
        ok = await deps.Database.block_happ_device(tg_id, device_id)
    except (TypeError, ValueError):
        ok = False
        device_id = 0
    except Exception as exc:
        deps.logger.error("[KEYS] Ошибка блокировки устройства: %s", exc, exc_info=True)
        await callback.answer(deps.t(lang, "who_connected_error"), show_alert=True)
        return
    if not ok:
        await callback.answer(deps.t(lang, "happ_device_not_found"), show_alert=True)
        return
    await callback.answer(deps.t(lang, "happ_device_blocked"))
    try:
        devices = await deps.Database.get_happ_devices(tg_id)
    except Exception as exc:
        deps.logger.error("[KEYS] Устройство заблокировано, но не удалось обновить экран: %s", exc, exc_info=True)
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            "\n\n".join((
                deps.t(lang, "happ_device_blocked"),
                deps.t(lang, "happ_device_blocked_effect"),
            )),
            reply_markup=deps.back_kb("keys_who_connected"),
            parse_mode="HTML",
            banner_name="connected",
        )
        return

    device = next((item for item in devices if int(item.get("id") or 0) == device_id), None)
    if device is None:
        await _show_device_list(callback, deps=deps, lang=lang)
        return
    await _show_device_details(callback, device, deps=deps, lang=lang, just_blocked=True)


deactivate_device = block_device


async def disconnect_device(callback, *, deps):
    tg_id = callback.from_user.id
    lang = await deps._get_user_lang(tg_id)
    try:
        device_id = _callback_device_id(callback.data, "happ_device_disconnect:")
        ok = await deps.Database.disconnect_happ_device(tg_id, device_id)
    except (TypeError, ValueError):
        ok = False
        device_id = 0
    except Exception as exc:
        deps.logger.error("[KEYS] Ошибка отключения устройства: %s", exc, exc_info=True)
        await callback.answer(deps.t(lang, "who_connected_error"), show_alert=True)
        return
    if not ok:
        await callback.answer(deps.t(lang, "happ_device_not_found"), show_alert=True)
        return
    await callback.answer(deps.t(lang, "happ_device_disconnected_alert"), show_alert=True)
    await _show_device_list(callback, deps=deps, lang=lang)


async def restore_device(callback, *, deps):
    tg_id = callback.from_user.id
    lang = await deps._get_user_lang(tg_id)
    try:
        device_id = _callback_device_id(callback.data, "happ_device_restore:")
        result = await deps.Database.restore_happ_device(tg_id, device_id)
    except (TypeError, ValueError):
        result = "not_found"
        device_id = 0
    except Exception as exc:
        deps.logger.error("[KEYS] Ошибка восстановления устройства: %s", exc, exc_info=True)
        await callback.answer(deps.t(lang, "who_connected_error"), show_alert=True)
        return

    if result == "device_limit_reached":
        await callback.answer(deps.t(lang, "happ_device_limit_reached"), show_alert=True)
        return
    if result == "account_blocked":
        await callback.answer(deps.t(lang, "happ_device_account_blocked"), show_alert=True)
        return
    if result not in {"restored", "already_active"}:
        await callback.answer(deps.t(lang, "happ_device_not_found"), show_alert=True)
        return

    message_key = (
        "happ_device_restored" if result == "restored" else "happ_device_already_active"
    )
    await callback.answer(deps.t(lang, message_key))
    try:
        devices = await deps.Database.get_happ_devices(tg_id)
    except Exception as exc:
        deps.logger.error(
            "[KEYS] Устройство восстановлено, но не удалось обновить экран: %s",
            exc,
            exc_info=True,
        )
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            "\n\n".join((
                deps.t(lang, message_key),
                deps.t(lang, "happ_device_restored_effect") if result == "restored" else "",
            )).strip(),
            reply_markup=deps.back_kb("keys_who_connected"),
            parse_mode="HTML",
            banner_name="connected",
        )
        return

    device = next((item for item in devices if int(item.get("id") or 0) == device_id), None)
    if device is None:
        await _show_device_list(callback, deps=deps, lang=lang)
        return
    await _show_device_details(
        callback, device, deps=deps, lang=lang, just_restored=result == "restored"
    )


def _callback_device_id(data: str, prefix: str) -> int:
    value = data.removeprefix(prefix)
    if not value.isdecimal():
        raise ValueError("invalid device id")
    return int(value)


async def _show_device_details(
    callback,
    device: dict,
    *,
    deps,
    lang: str,
    just_blocked: bool = False,
    just_restored: bool = False,
    just_deactivated: bool = False,
) -> None:
    device_id = int(device["id"])
    os_name = html.escape(str(device.get("device_os") or "—"))
    os_version = html.escape(str(device.get("os_version") or "").strip())
    os_details = f"{os_name} {os_version}".strip()
    active = device.get("blocked_at") is None
    status = deps.t(lang, "happ_device_active" if active else "happ_device_inactive")
    is_blocked_effect = just_blocked or just_deactivated
    is_desktop = any(k in os_name.lower() for k in ("win", "linux", "mac", "osx"))
    title = deps.t(lang, "happ_device_title")
    if is_desktop:
        title = title.replace("📱", "💻")
    text = "\n\n".join((
        title,
        deps._format_happ_device(device, lang),
        deps.t(lang, "happ_device_os", os=os_details),
        status,
        deps.t(lang, "happ_device_blocked_effect") if is_blocked_effect else "",
        deps.t(lang, "happ_device_restored_effect") if just_restored else "",
    ))
    text = "\n\n".join(section for section in text.split("\n\n") if section)
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        text,
        reply_markup=deps.happ_device_detail_kb(device_id, active=active, lang=lang),
        parse_mode="HTML",
        banner_name="connected",
    )


async def back_to_devices(callback, *, deps):
    await callback.answer()
    await _show_device_list(callback, deps=deps)
