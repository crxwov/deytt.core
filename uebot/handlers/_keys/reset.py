"""Подтверждение и выполнение reset-flow VPN-ключей."""

from contextlib import asynccontextmanager
import html
import json

from utils.key_operations import owner_key_operation


@asynccontextmanager
async def _maybe_transaction(database):
    tx = getattr(database, "transaction", None)
    pool = getattr(database, "_pool", None)
    if callable(tx) and pool is not None and callable(getattr(pool, "acquire", None)):
        async with tx():
            yield
    else:
        yield


async def _deactivate_checked(database, tg_id: int, client_type: str) -> None:
    if await database.deactivate_user_clients(tg_id, client_type) is False:
        raise RuntimeError(f"не удалось деактивировать ключи {client_type}")


async def _create_checked(database, **kwargs) -> None:
    created = await database.create_client(**kwargs)
    if created is False or (getattr(database, "_pool", None) is not None and created is None):
        raise RuntimeError("не удалось создать новый ключ")


async def _remove_awg31_peers(tg_id: int, *, deps) -> None:
    clients = await deps.Database.get_user_clients(tg_id)
    failures = []
    for client in clients:
        if client.get("type") != "wireguard31" or not client.get("client_pubkey"):
            continue
        host, port = deps._awg_endpoint(client.get("config", ""))
        removed = await deps._remove_awg_peer_from_server(
            client["client_pubkey"], port=port or deps.AWG31_PORT, host=host
        )
        if not removed:
            failures.append(client["client_pubkey"][:8])
    if failures:
        raise RuntimeError("не удалось удалить AWG31-пиры: " + ", ".join(failures))


async def _remove_all_awg_peers(tg_id: int, *, deps) -> None:
    if hasattr(deps, "_remove_all_user_awg_peers") and (
        getattr(deps.Database, "_pool", None) is None
        or getattr(deps._remove_all_user_awg_peers, "__name__", "") != "_remove_all_user_awg_peers"
    ):
        await deps._remove_all_user_awg_peers(tg_id)
        return
    if hasattr(deps, "_remove_all_user_awg_peers"):
        await deps._remove_all_user_awg_peers(tg_id)
        return
    clients = await deps.Database.get_user_clients(tg_id)
    failures = []
    for client in clients:
        if client.get("type") not in ("wireguard", "wireguard31") or not client.get("client_pubkey"):
            continue
        host, port = deps._awg_endpoint(client.get("config", ""))
        default_port = (
            deps.AWG31_PORT
            if client.get("type") == "wireguard31"
            else getattr(deps, "STANDARD_AWG_PORT", 51820)
        )
        removed = await deps._remove_awg_peer_from_server(
            client["client_pubkey"], port=port or default_port, host=host
        )
        if not removed:
            failures.append(client["client_pubkey"][:8])
    if failures:
        raise RuntimeError("не удалось удалить AWG-пиры: " + ", ".join(failures))


async def confirm_reset_keys(callback, *, deps):
    await callback.answer()
    lang = await deps._get_user_lang(callback.from_user.id)
    text = (
        f"{deps.t(lang, 'keys_reset_confirm_title')}\n\n"
        f"{deps.t(lang, 'keys_reset_confirm_text')}"
    )
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        text,
        reply_markup=deps.reset_keys_confirm_kb(lang),
        parse_mode="HTML",
        banner_name="keys",
    )


async def reset_all_keys(callback, *, deps):
    await callback.answer()
    tg_id = callback.from_user.id
    username = callback.from_user.username or f"user_{tg_id}"
    lang = await deps._get_user_lang(tg_id)
    if not await deps._require_main_key_subscription(callback, lang):
        return
    steps = [deps.t(lang, f"keys_reset_step{number}") for number in range(1, 4)]
    await deps.MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id, steps[0], banner_name="keys"
    )
    for step_text in steps[1:]:
        await deps.asyncio.sleep(1.5)
        await deps.MessageManager.send_or_edit(
            callback.bot, callback.message.chat.id, step_text, banner_name="keys"
        )
    try:
        async with owner_key_operation(tg_id):
            if not await deps._require_main_key_subscription(callback, lang):
                return
            if not deps.AWG31_BETA_ENABLED or not deps.AWG31_SERVERS:
                raise RuntimeError("AmneziaWG 3.1 is unavailable")
            await _remove_all_awg_peers(tg_id, deps=deps)
            async with _maybe_transaction(deps.Database):
                new_token = await deps.Database.regenerate_sub_token(tg_id)
                hysteria_url = deps._generate_hysteria_url(new_token)
                await _deactivate_checked(deps.Database, tg_id, "hysteria")
                await _deactivate_checked(deps.Database, tg_id, "multi")
                await deps.Database.execute("DELETE FROM happ_devices WHERE tg_id=$1", tg_id)
                await deps.Database.execute("DELETE FROM deytt_app_devices WHERE tg_id=$1", tg_id)
                await _create_checked(
                    deps.Database,
                    tg_id=tg_id,
                    name=username,
                    client_type="hysteria",
                    config=json.dumps({"sub_token": new_token, "hysteria_sub_url": hysteria_url}),
                )
                await _deactivate_checked(deps.Database, tg_id, "wireguard")
                await _deactivate_checked(deps.Database, tg_id, "wireguard31")
            await deps._ensure_awg31_configs(tg_id, username=username)
            await deps._sync_xray_clients()
            result_text = (
                f"{deps.t(lang, 'keys_reset_success')}\n\n"
                f"{deps.t(lang, 'result_hysteria_key')}\n\n"
                f"{deps.t(lang, 'result_awg_keys')}\n"
                f"{deps.t(lang, 'result_configure_again')}"
            )
            await deps.MessageManager.send_or_edit(
                callback.bot,
                callback.message.chat.id,
                result_text,
                reply_markup=deps.keys_created_kb(lang=lang),
                parse_mode="HTML",
                banner_name="keys",
            )
            await deps.Database.log_action(tg_id, "keys_reset", "all")
    except Exception as exc:
        deps.logger.error("[KEYS] Ошибка сброса: %s", exc, exc_info=True)
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            deps.t(lang, "keys_reset_error"),
            reply_markup=deps.retry_or_back_kb(lang),
            banner_name="keys",
        )


async def reset_single_protocol(callback, *, deps):
    await callback.answer()
    tg_id = callback.from_user.id
    username = callback.from_user.username or f"user_{tg_id}"
    lang = await deps._get_user_lang(tg_id)
    if not await deps._require_main_key_subscription(callback, lang):
        return
    is_hysteria = callback.data == "keys_reset_hysteria"
    is_awg31 = callback.data == "keys_reset_awg31"
    if not (is_hysteria or is_awg31):
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            deps.t(lang, "keys_legacy_awg_reset_unavailable"),
            reply_markup=deps.back_kb("back_keys"),
            parse_mode="HTML",
            banner_name="amneziawg",
        )
        return
    protocol_name = "hysteria" if is_hysteria else "amneziawg31" if is_awg31 else "amneziawg"
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        deps.t(lang, "keys_reset_step1"),
        banner_name="happ" if is_hysteria else "amneziawg",
    )
    try:
        async with owner_key_operation(tg_id):
            if not await deps._require_main_key_subscription(callback, lang):
                return
            if is_awg31 and (not deps.AWG31_BETA_ENABLED or not deps.AWG31_SERVERS):
                raise RuntimeError("AmneziaWG 3.1 is unavailable")
            if is_hysteria:
                async with _maybe_transaction(deps.Database):
                    new_token = await deps.Database.regenerate_sub_token(tg_id)
                    hysteria_url = deps._generate_hysteria_url(new_token)
                    await _deactivate_checked(deps.Database, tg_id, "hysteria")
                    await _deactivate_checked(deps.Database, tg_id, "multi")
                    await deps.Database.execute("DELETE FROM happ_devices WHERE tg_id=$1", tg_id)
                    await deps.Database.execute("DELETE FROM deytt_app_devices WHERE tg_id=$1", tg_id)
                    await _create_checked(
                        deps.Database,
                        tg_id=tg_id,
                        name=username,
                        client_type="hysteria",
                        config=json.dumps({"sub_token": new_token, "hysteria_sub_url": hysteria_url}),
                    )
                await deps._sync_xray_clients()
                result_text = (
                    f"{deps.t(lang, 'keys_reset_success')}\n\n"
                    f"{deps.t(lang, 'result_hysteria_key')}\n"
                    f"{deps.t(lang, 'happ_key_line', link=html.escape(hysteria_url))}"
                )
                keyboard = deps.keys_manage_hysteria_kb(hysteria_url, lang)
            elif is_awg31:
                await _remove_awg31_peers(tg_id, deps=deps)
                async with _maybe_transaction(deps.Database):
                    await _deactivate_checked(deps.Database, tg_id, "wireguard31")
                await deps._ensure_awg31_configs(tg_id, username=username)
                result_text = (
                    f"{deps.t(lang, 'keys_reset_success')}\n\n"
                    f"{deps.t(lang, 'result_awg_keys')}"
                )
                sub_token = await deps.Database.get_sub_token(tg_id)
                if not sub_token:
                    sub_token = await deps.Database.regenerate_sub_token(tg_id)
                description = await deps._subscription_display_name(tg_id)
                import_url = (
                    deps._generate_amnezia_url_for_description(
                        sub_token, description, version="31"
                    )
                    if sub_token else ""
                )
                keyboard = deps.keys_manage_awg31_kb(import_url, lang)
            else:
                raise RuntimeError("unsupported key reset action")
            await deps.MessageManager.send_or_edit(
                callback.bot,
                callback.message.chat.id,
                text=result_text,
                reply_markup=keyboard,
                parse_mode="HTML",
                banner_name="happ" if is_hysteria else "amneziawg",
            )
            await deps.Database.log_action(tg_id, "keys_reset", protocol_name)
    except Exception as exc:
        deps.logger.error(
            "[KEYS] Ошибка сброса %s: %s", protocol_name, exc, exc_info=True
        )
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            text=deps.t(lang, "keys_reset_error"),
            reply_markup=deps.back_kb("back_keys"),
            banner_name="happ" if is_hysteria else "amneziawg",
        )
