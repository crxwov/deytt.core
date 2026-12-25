"""Создание Happ и AmneziaWG 3.1 ключей."""

import json

from utils.key_operations import owner_key_operation

async def create_keys(callback, *, deps):
    await callback.answer()
    tg_id = callback.from_user.id
    username = callback.from_user.username or f"user_{tg_id}"
    lang = await deps._get_user_lang(tg_id)
    if not await deps._require_main_key_subscription(callback, lang):
        return
    steps = [deps.t(lang, f"keys_generating_step{number}") for number in range(1, 4)]
    tips = deps.get_tips(lang)
    tip = deps.random.choice(tips) if tips else ""
    await deps.MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id, f"{steps[0]}\n\n{tip}",
        banner_name="keys",
    )
    for step_text in steps[1:]:
        # Yield to other updates without forcing every user to wait four seconds.
        await deps.asyncio.sleep(0)
        await deps.MessageManager.send_or_edit(
            callback.bot, callback.message.chat.id, f"{step_text}\n\n{tip}",
            banner_name="keys",
        )
    try:
        async with owner_key_operation(tg_id):
            if not await deps._require_main_key_subscription(callback, lang):
                return
            if not deps.AWG31_BETA_ENABLED or not deps.AWG31_SERVERS:
                raise RuntimeError("AmneziaWG 3.1 is unavailable")
            sub_token = await deps.Database.get_sub_token(tg_id)
            if not sub_token:
                sub_token = await deps.Database.regenerate_sub_token(tg_id)
            await deps._ensure_awg15_config(tg_id, username=username)
            await deps._ensure_awg31_configs(tg_id, username=username)
            hysteria_url = deps._generate_hysteria_url(sub_token)
            if not await deps.Database.get_client_by_type(tg_id, "hysteria"):
                await deps.Database.create_client(
                    tg_id=tg_id,
                    name=f"{username}_hy",
                    client_type="hysteria",
                    config=json.dumps({"sub_token": sub_token, "hysteria_sub_url": hysteria_url}),
                )
            try:
                from utils import admin_client
                await admin_client.issue_proxy_plan(tg_id, 1, note="self")
            except Exception as exc:
                deps.logger.warning("[KEYS] auto proxy plan issuance skipped: %s", exc)
            await deps._show_keys_section(callback.bot, callback.message.chat.id, tg_id, lang)
            await deps.Database.log_action(tg_id, "keys_created")
    except Exception as exc:
        deps.logger.error("[KEYS] Ошибка генерации: %s", exc, exc_info=True)
        text = f"{deps.t(lang, 'keys_error')}\n\n{deps.t(lang, 'keys_error_retry')}"
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            text,
            reply_markup=deps.retry_or_back_kb(lang),
            banner_name="keys",
        )
