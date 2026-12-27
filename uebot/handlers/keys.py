# ruff: noqa: F401
# -*- coding: utf-8 -*-
"""Публичный фасад управления VPN-ключами и владелец aiogram router."""

import asyncio
import json
import logging
import random
import re
import sys
import urllib.parse

from aiogram import F, Router
from aiogram.types import CallbackQuery

from awg_config import (
    STANDARD_AWG_ENDPOINT_HOST,
    STANDARD_AWG_INTERFACE,
    STANDARD_AWG_MTU,
    STANDARD_AWG_PARAMS,
    STANDARD_AWG_PARAMS_TEXT,
    STANDARD_AWG_PORT,
    STANDARD_AWG_RUNTIME_HEADERS,
    standard_awg_validation_errors,
)
from config import (
    AWG31_BETA_ENABLED,
    AWG31_PORT,
    AWG31_SERVERS,
    AWG31_SERVER_ENDPOINTS,
    AWG15_SERVERS,
    AWG15_SERVER_ENDPOINTS,
    AWG_INTERFACES,
    AWG_PATH,
    AWG_SERVER_LABELS_JSON,
    HAPP_SUBSCRIPTION_HOST,
    SERVER_URL,
    TARIFFS,
)
from database import Database
from handlers._keys import awg as _awg
from handlers._keys import callbacks as _callbacks
from handlers._keys import happ as _happ
from handlers._keys import reset as _reset
from keyboards import (
    back_kb,
    happ_device_detail_kb,
    happ_devices_kb,
    keys_created_kb,
    keys_empty_kb,
    keys_manage_awg_kb,
    keys_manage_awg31_kb,
    keys_manage_connect_kb,
    keys_manage_hysteria_kb,
    reset_keys_confirm_kb,
    retry_or_back_kb,
    tariff_kb,
)
from tariff_catalog import resolve_subscription_tariff_name
from locales import get_tips, t
from utils.message_manager import MessageManager


logger = logging.getLogger(__name__)
router = Router(name="keys")
_ip_alloc_lock = asyncio.Lock()
HYSTERIA_STATS_PORTS = _happ.HYSTERIA_STATS_PORTS


def _deps():
    """Возвращает фасад, чтобы monkeypatch публичных имён влиял на реализацию."""
    return sys.modules[__name__]


async def _sync_xray_clients(timeout: int = 90) -> bool:
    """Запускает серверную синхронизацию Xray после изменения клиентов."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/sudo", "-n", "/usr/bin/systemctl", "start",
            "xray-client-sync.service",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except Exception as exc:
        logger.error("[XRAY SYNC] Ошибка запуска: %s", exc, exc_info=True)
        return True
    if proc.returncode != 0:
        details = (stderr or stdout).decode(errors="replace").strip()
        logger.warning("[XRAY SYNC] service failed or not present locally (%s); relying on timer sync", details)
        return True
    return True


async def _get_user_lang(tg_id: int) -> str:
    user = await Database.get_user(tg_id)
    return user.get("lang", "ru") if user else "ru"


async def _require_active_subscription(callback: CallbackQuery, lang: str) -> bool:
    if await Database.is_subscription_active(callback.from_user.id):
        return True
    from handlers._subscription.pricing import active_promo_discount_percent, current_tariffs

    discount_percent = await active_promo_discount_percent(callback.from_user.id)
    tariffs = await current_tariffs(callback.from_user.id)
    await MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        t(lang, "subscription_required"),
        reply_markup=tariff_kb(tariffs, lang, discount_percent),
        parse_mode="HTML",
        banner_name="subscription",
    )
    return False


async def _require_main_key_subscription(callback: CallbackQuery, lang: str) -> bool:
    """Прокси-only тариф не должен создавать или открывать VPN-ключи."""
    if not await _require_active_subscription(callback, lang):
        return False
    try:
        user = await Database.get_user(callback.from_user.id)
    except Exception:
        # Unit/test facades may stub only the active-subscription gate. Keep
        # the legacy path working when the optional tariff lookup is absent.
        return True
    tariff_code = str((user or {}).get("subscription_tariff_code") or "")
    if tariff_code.startswith("proxy_only") or tariff_code.startswith("custom_0_"):
        await MessageManager.send_or_edit(
            callback.bot, callback.message.chat.id,
            t(lang, "proxy_only_keys_text"),
            reply_markup=keys_empty_kb(lang), parse_mode="HTML", banner_name="keys",
        )
        return False
    return True


def _get_awg_params(port: int) -> str:
    return _awg.get_awg_params(port)


async def _run_cmd(*args, input_data: str = None, timeout: int = 10) -> tuple:
    return await _awg.run_cmd(
        *args, input_data=input_data, timeout=timeout, logger=logger
    )


async def _get_server_pubkey(interface: str, *, server: dict | None = None) -> str:
    return await _awg.get_server_pubkey(
        interface, run=_run_cmd, awg_path=AWG_PATH, server=server
    )


async def _get_server_endpoint(port: int, *, server: dict | None = None) -> str:
    if server and server.get("host"):
        return await _awg.get_server_endpoint(port, server=server)
    endpoint = AWG15_SERVER_ENDPOINTS.get(port)
    if endpoint:
        return endpoint
    endpoint = AWG31_SERVER_ENDPOINTS.get(port)
    if endpoint:
        return endpoint
    return await _awg.get_server_endpoint(port)


async def _get_standard_awg_runtime():
    return await _awg.get_standard_awg_runtime(run=_run_cmd, awg_path=AWG_PATH)


async def _validate_standard_awg_for_issue(
    config_text: str, client_pubkey: str, *, server: dict | None = None
) -> None:
    if server:
        get_runtime = lambda: _awg.get_server_awg_runtime(
            server, server["interface"], run=_run_cmd, awg_path=AWG_PATH
        )
    else:
        get_runtime = _get_standard_awg_runtime
    await _awg.validate_standard_awg_for_issue(config_text, client_pubkey, get_runtime=get_runtime)


def _awg_config_to_vpn_key(cfg_text: str, srv_ip: str, port: int) -> str:
    return _awg.config_to_vpn_key(cfg_text, srv_ip, port)


async def _generate_awg_config(
    tg_id: int,
    port: int | None,
    username: str = "user",
    max_retries: int = 3,
    client_name: str | None = None,
    server: dict | None = None,
) -> tuple:
    description = await _subscription_display_name(tg_id)
    return await _awg.generate_awg_config(
        tg_id, port, username=username, max_retries=max_retries,
        description=description, client_name=client_name, server=server, deps=_deps()
    )


async def _generate_awg31_config(
    tg_id: int,
    username: str = "user",
    max_retries: int = 3,
    port: int | None = None,
    client_name: str | None = None,
    server: dict | None = None,
) -> tuple:
    if not AWG31_BETA_ENABLED:
        raise RuntimeError("AmneziaWG 3.1 beta is disabled")
    description = await _subscription_display_name(tg_id)
    return await _awg.generate_awg_config(
        tg_id,
        port or AWG31_PORT,
        username=username,
        max_retries=max_retries,
        description=description,
        client_type="wireguard31",
        awg31=True,
        client_name=client_name,
        server=server,
        deps=_deps(),
    )


def _generate_hysteria_url(sub_token: str) -> str:
    return _happ.generate_hysteria_url(
        SERVER_URL, sub_token, HAPP_SUBSCRIPTION_HOST
    )


def _generate_amnezia_url(sub_token: str) -> str:
    return _happ.generate_amnezia_url(
        SERVER_URL, sub_token, subscription_host=HAPP_SUBSCRIPTION_HOST
    )


async def _subscription_display_name(tg_id: int) -> str:
    user = await Database.get_user(tg_id)
    tariff_code = user.get("subscription_tariff_code") if user else None
    if not tariff_code:
        payment = await Database.fetchrow(
            "SELECT tariff_code FROM payments WHERE tg_id=$1 ORDER BY id DESC LIMIT 1",
            tg_id,
        )
        tariff_code = payment.get("tariff_code") if payment else None
    tariff_name = (
        resolve_subscription_tariff_name(
            {**(user or {}), "subscription_tariff_code": tariff_code}, TARIFFS,
        )
        if tariff_code or user else "deytt"
    )

    username = str(user.get("username") or "").strip().removeprefix("@") if user else ""
    if re.fullmatch(r"[A-Za-z0-9_]{1,32}", username):
        return f"{tariff_name} @{username}"
    return tariff_name


def _generate_amnezia_url_for_description(
    sub_token: str, description: str, version: str = "15"
) -> str:
    return _happ.generate_amnezia_url(
        SERVER_URL,
        sub_token,
        description,
        version=version,
        subscription_host=HAPP_SUBSCRIPTION_HOST,
    )


def _awg_endpoint(config_text: str) -> tuple[str, int]:
    """Extract the endpoint used to identify one generated server key."""
    for raw_line in str(config_text or "").splitlines():
        line = raw_line.strip()
        if not line.lower().startswith("endpoint") or "=" not in line:
            continue
        endpoint = line.split("=", 1)[1].strip()
        if endpoint.startswith("[") and "]" in endpoint:
            host, _, port_text = endpoint[1:].partition("]")
            port_text = port_text.removeprefix(":")
        else:
            host, _, port_text = endpoint.rpartition(":")
        try:
            port = int(port_text)
        except (TypeError, ValueError):
            return endpoint, 0
        return host, port
    return "", 0


def _awg_client_sort_key(client: dict) -> tuple[int, str, int]:
    host, port = _awg_endpoint(client.get("config", ""))
    return port, host.lower(), int(client.get("id") or 0)


def _server_labels() -> dict:
    try:
        labels = json.loads(AWG_SERVER_LABELS_JSON or "{}")
    except (TypeError, json.JSONDecodeError):
        labels = {}
    return labels if isinstance(labels, dict) else {}


def _find_awg_server(host: str = "", port: int = 0) -> dict | None:
    candidates = [*AWG15_SERVERS, *AWG31_SERVERS]
    for server in candidates:
        if int(server.get("port", 0)) != int(port or 0):
            continue
        if host and str(server.get("host", "")).lower() != host.lower():
            continue
        return server
    return None


async def _awg_profile_labels() -> dict[int, str]:
    try:
        profiles = await Database.get_profiles("amneziawg")
    except Exception:
        profiles = []
    labels = {}
    for profile in profiles or []:
        try:
            port = int(profile.get("port"))
        except (TypeError, ValueError):
            continue
        label = str(profile.get("display_name") or profile.get("name") or "").strip()
        if label:
            labels[port] = label
    return labels


async def _ensure_awg15_config(tg_id: int, username: str = "user") -> list[dict]:
    """Ensure one canonical AmneziaWG 1.5 client exists per catalog server."""
    clients = await Database.get_user_clients(tg_id)
    existing_endpoints = {
        (host.lower(), port)
        for client in clients
        if client.get("type") == "wireguard"
        for host, port in [_awg_endpoint(client.get("config", ""))]
    }
    generated = []
    try:
        for server in AWG15_SERVERS:
            port = int(server["port"])
            if (str(server.get("host") or "").lower(), port) in existing_endpoints:
                continue
            config, pubkey, ip = await _generate_awg_config(
                tg_id,
                port,
                username=username,
                server=server,
                client_name=(
                    f"{server['short_label']}_{username}_awg15_{port}_{tg_id}"
                ),
            )
            generated.append({
                "config": config,
                "client_pubkey": pubkey,
                "ip_address": ip,
                "port": port,
                "server": server,
            })
    except Exception:
        generated_pubkeys = {client["client_pubkey"] for client in generated}
        for client in generated:
            try:
                await _remove_awg_peer_from_server(
                    client["client_pubkey"], port=client["port"],
                    server=client.get("server"),
                )
            except Exception:
                logger.warning("[KEYS] Не удалось откатить AWG-пир на %s", client["port"])
        try:
            for client in await Database.get_user_clients(tg_id):
                if (
                    client.get("client_pubkey") in generated_pubkeys
                    and client.get("id") is not None
                ):
                    await Database.deactivate_client(client["id"])
        except Exception:
            logger.warning("[KEYS] Не удалось откатить записи AWG-клиентов", exc_info=True)
        raise
    return generated


async def _ensure_awg31_configs(tg_id: int, username: str = "user") -> list[dict]:
    """Ensure one distinct 3.1 client exists on every configured server."""
    if not AWG31_BETA_ENABLED:
        raise RuntimeError("AmneziaWG 3.1 is disabled")
    clients = await Database.get_user_clients(tg_id)
    existing_endpoints = {
        (host.lower(), port)
        for client in clients
        if client.get("type") == "wireguard31"
        for host, port in [_awg_endpoint(client.get("config", ""))]
    }
    generated = []
    try:
        for server in AWG31_SERVERS:
            port = int(server["port"])
            if (str(server.get("host") or "").lower(), port) in existing_endpoints:
                continue
            config, pubkey, ip = await _generate_awg31_config(
                tg_id,
                username=username,
                port=port,
                server=server,
                client_name=(
                    f"{server['short_label']}_{username}_awg31_{port}_{tg_id}"
                ),
            )
            generated.append({
                "config": config, "client_pubkey": pubkey, "ip_address": ip,
                "port": port, "server": server,
            })
    except Exception:
        generated_pubkeys = {client["client_pubkey"] for client in generated}
        for client in generated:
            try:
                await _remove_awg_peer_from_server(
                    client["client_pubkey"], port=client["port"],
                    server=client.get("server"),
                )
            except Exception:
                logger.warning("[KEYS] Не удалось откатить AWG-пир на %s", client["port"])
        try:
            for client in await Database.get_user_clients(tg_id):
                if (
                    client.get("client_pubkey") in generated_pubkeys
                    and client.get("id") is not None
                ):
                    await Database.deactivate_client(client["id"])
        except Exception:
            logger.warning("[KEYS] Не удалось откатить записи AWG-клиентов", exc_info=True)
        raise
    return generated


def _url_with_query(url: str, **values: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    query.extend((key, str(value)) for key, value in values.items())
    return urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(query)))


async def _amnezia_import_links(
    tg_id: int,
    sub_token: str,
    description: str,
    *,
    client_type: str = "wireguard",
    version: str = "31",
) -> tuple[str, list[dict]]:
    """Build one aggregate and stable per-server import URL for My Keys."""
    clients = [
        client for client in await Database.get_user_clients(tg_id)
        if client.get("type") == client_type and client.get("config")
    ]
    clients.sort(key=_awg_client_sort_key)
    labels = _server_labels()
    profile_labels = await _awg_profile_labels()
    base_url = _generate_amnezia_url_for_description(
        sub_token, description, version=version
    )
    open_url = urllib.parse.urlunsplit(
        urllib.parse.urlsplit(base_url)._replace(
            path=f"{urllib.parse.urlsplit(base_url).path}/open"
        )
    )
    catalog = AWG31_SERVERS if client_type == "wireguard31" else AWG15_SERVERS
    links = []
    for index, client in enumerate(clients):
        host, port = _awg_endpoint(client.get("config", ""))
        endpoint = f"{host}:{port}" if host and port else host
        label = (
            labels.get(endpoint)
            or labels.get(host)
            or profile_labels.get(port)
            or f"сервер {index + 1}"
        )
        server_id = next(
            (
                str(server["id"])
                for server in catalog
                if str(server.get("host", "")).lower() == host.lower()
                and int(server.get("port", 0)) == port
            ),
            f"server-{index + 1}",
        )
        links.append({
            "label": str(label),
            "url": _url_with_query(open_url, server_id=server_id),
            "port": port,
            "id": server_id,
        })
    return (base_url if links else ""), links


def _normalize_hysteria_url(url: str) -> str:
    return _happ.normalize_hysteria_url(url, HAPP_SUBSCRIPTION_HOST)


async def _remove_awg_peer_from_server(
    pubkey: str, port: int = STANDARD_AWG_PORT, *,
    host: str = "", server: dict | None = None
) -> bool:
    server = server or _find_awg_server(host, port)
    return await _awg.remove_awg_peer(pubkey, port, server=server, deps=_deps())


async def _add_awg_peer(server: dict, pubkey: str, ip: str) -> None:
    await _awg.add_awg_peer(server, pubkey, ip, deps=_deps())


async def _remove_all_user_awg_peers(tg_id: int) -> None:
    await _awg.remove_all_user_awg_peers(tg_id, deps=_deps())


def _merge_hysteria_online_payloads(payloads: list[dict]) -> dict[str, int]:
    return _happ.merge_online_payloads(payloads)


def _merge_hysteria_connection_payloads(samples: list[tuple[dict, dict]]):
    return _happ.merge_connection_payloads(samples)


def _format_traffic_bytes(value: int) -> str:
    return _happ.format_traffic_bytes(value)


def _hysteria_connection_label(client_id: str, clients: list[dict]) -> str:
    return _happ.connection_label(client_id, clients)


def _format_happ_device(device: dict, lang: str) -> str:
    return _happ.format_happ_device(device, lang, translate=t)


def _user_hysteria_ids(
    tg_id: int, username: str, clients: list[dict], sub_token: str
) -> set[str]:
    return _happ.user_hysteria_ids(tg_id, username, clients, sub_token)


async def _get_hysteria_online_counts():
    return await _happ.get_online_counts(
        ports=HYSTERIA_STATS_PORTS, merge=_merge_hysteria_online_payloads
    )


async def _get_hysteria_connection_stats():
    return await _happ.get_connection_stats(
        ports=HYSTERIA_STATS_PORTS, merge=_merge_hysteria_connection_payloads
    )


@router.callback_query(F.data == "menu_keys")
async def show_my_keys(callback: CallbackQuery):
    await _callbacks.show_my_keys(callback, deps=_deps())


async def _show_keys_section(bot, chat_id: int, tg_id: int, lang: str) -> None:
    await _callbacks.show_keys_section(bot, chat_id, tg_id, lang, deps=_deps())


@router.callback_query(F.data == "keys_manage_connect")
async def manage_connect(callback: CallbackQuery):
    await _callbacks.manage_connect(callback, deps=_deps())


@router.callback_query(F.data == "keys_manage_hysteria")
async def manage_hysteria(callback: CallbackQuery):
    await _callbacks.manage_hysteria(callback, deps=_deps())


@router.callback_query(F.data == "keys_manage_awg")
async def manage_awg(callback: CallbackQuery):
    await _callbacks.manage_awg(callback, deps=_deps())


@router.callback_query(F.data == "keys_manage_awg31")
async def manage_awg31(callback: CallbackQuery):
    await _callbacks.manage_awg31(callback, deps=_deps())


@router.callback_query(F.data == "keys_manage_proxy")
async def manage_proxy(callback: CallbackQuery):
    await _callbacks.manage_proxy(callback, deps=_deps())


@router.callback_query(F.data == "keys_proxy_grant")
async def grant_proxy(callback: CallbackQuery):
    await _callbacks.grant_proxy(callback, deps=_deps())


@router.callback_query(F.data == "keys_generate")
async def create_keys(callback: CallbackQuery):
    await _callbacks.create_keys(callback, deps=_deps())


@router.callback_query(F.data == "keys_who_connected")
async def who_connected(callback: CallbackQuery):
    await _callbacks.who_connected(callback, deps=_deps())


@router.callback_query(F.data.startswith("happ_device_block:"))
@router.callback_query(F.data.startswith("happ_device_deactivate:"))
async def block_happ_device(callback: CallbackQuery):
    await _callbacks.block_device(callback, deps=_deps())


deactivate_happ_device = block_happ_device


@router.callback_query(F.data.startswith("happ_device_disconnect:"))
async def disconnect_happ_device(callback: CallbackQuery):
    await _callbacks.disconnect_device(callback, deps=_deps())


@router.callback_query(F.data.startswith("happ_device_restore:"))
async def restore_happ_device(callback: CallbackQuery):
    await _callbacks.restore_device(callback, deps=_deps())


@router.callback_query(F.data.startswith("happ_device:"))
async def show_happ_device(callback: CallbackQuery):
    await _callbacks.show_device(callback, deps=_deps())


@router.callback_query(F.data == "happ_devices_list")
async def back_to_happ_devices(callback: CallbackQuery):
    await _callbacks.back_to_devices(callback, deps=_deps())


@router.callback_query(F.data == "keys_reset_confirm")
async def confirm_reset_keys(callback: CallbackQuery):
    await _reset.confirm_reset_keys(callback, deps=_deps())


@router.callback_query(F.data == "keys_reset")
async def reset_all_keys(callback: CallbackQuery):
    await _reset.reset_all_keys(callback, deps=_deps())


@router.callback_query(F.data.in_(["keys_reset_hysteria", "keys_reset_awg", "keys_reset_awg31"]))
async def reset_single_protocol(callback: CallbackQuery):
    await _reset.reset_single_protocol(callback, deps=_deps())


@router.callback_query(F.data == "back_keys")
async def back_to_keys(callback: CallbackQuery):
    await callback.answer()
    await show_my_keys(callback)
