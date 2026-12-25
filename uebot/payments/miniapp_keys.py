"""Authenticated cabinet bridge to the bot's existing key lifecycle helpers."""

import asyncio
import json
import logging
import secrets

from aiohttp import web

from config import MINIAPP_INTERNAL_TOKEN, REQUIRED_CHANNEL_ID
from database import Database
from middlewares.channel_subscription_middleware import is_active_channel_member
from utils.key_operations import OwnerKeysBusy, owner_key_operation

logger = logging.getLogger(__name__)
CHANNEL_CHECK_SECONDS = 10
SCOPES = {"all", "happ", "awg"}


class KeysBridgeError(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code
        super().__init__(code)


def _key_service():
    from handlers import keys
    return keys


async def _require_user(tg_id: int, bot) -> dict:
    user = await Database.get_user(tg_id)
    if not user:
        raise KeysBridgeError(404, "not_registered")
    if user.get("blocked_at") is not None:
        raise KeysBridgeError(403, "blocked")
    if user.get("access_type") not in {"trial", "premium"} or not await Database.is_subscription_active(tg_id):
        raise KeysBridgeError(403, "subscription_required")
    tariff = str(user.get("subscription_tariff_code") or "")
    if tariff.startswith(("proxy_only", "custom_0_")):
        raise KeysBridgeError(403, "proxy_only")
    if not str(REQUIRED_CHANNEL_ID or "").strip():
        raise KeysBridgeError(503, "channel_check_unavailable")
    try:
        member = await asyncio.wait_for(
            bot.get_chat_member(REQUIRED_CHANNEL_ID, tg_id), CHANNEL_CHECK_SECONDS
        )
        is_member = is_active_channel_member(member)
        await Database.set_channel_membership_check(tg_id, is_member)
    except Exception as error:
        logger.warning("[KEYS] miniapp channel check failed: %s", type(error).__name__)
        raise KeysBridgeError(503, "channel_check_unavailable") from None
    if not is_member:
        raise KeysBridgeError(403, "channel_required")
    return user


def _require_awg_available(deps):
    # Validate both variants before a reset can remove any working peer.
    if not deps.AWG15_SERVERS or not deps.AWG31_BETA_ENABLED or not deps.AWG31_SERVERS:
        raise KeysBridgeError(503, "key_generation_unavailable")


async def _ensure_happ(tg_id: int, token: str, deps) -> int:
    existing = await Database.get_client_by_type(tg_id, "hysteria")
    if existing:
        try:
            config = json.loads(existing.get("config") or "{}")
        except (TypeError, ValueError):
            config = {}
        if isinstance(config, dict) and config.get("sub_token") == token:
            return 0
    # Ownership is checked by Database.create_client's conflict condition.
    name = (existing or {}).get("name") or f"miniapp_happ_{tg_id}"
    created = await Database.create_client(
        tg_id=tg_id, name=name, client_type="hysteria",
        config=json.dumps({
            "sub_token": token, "hysteria_sub_url": deps._generate_hysteria_url(token),
        }),
    )
    if created is None:
        raise RuntimeError("happ client creation failed")
    return 1


async def _ensure_awg(tg_id: int, username: str, deps) -> dict:
    generated15 = await deps._ensure_awg15_config(tg_id, username=username)
    generated31 = await deps._ensure_awg31_configs(tg_id, username=username)
    return {"generated_awg15": len(generated15), "generated_awg31": len(generated31)}


async def _generate(tg_id: int, user: dict, deps) -> dict:
    _require_awg_available(deps)
    result = await _ensure_awg(tg_id, user.get("username") or f"user_{tg_id}", deps)
    token = await Database.get_sub_token(tg_id)
    if not token:
        token = await Database.regenerate_sub_token(tg_id)
    if not token:
        raise RuntimeError("subscription token creation failed")
    result.update(generated_happ=await _ensure_happ(tg_id, token, deps), removed_awg=0)
    # A retry may find already-created clients after a previous sync failure.
    if not await deps._sync_xray_clients():
        raise RuntimeError("client sync failed")
    await Database.log_action(tg_id, "keys_created", "miniapp")
    return result


async def _reset(tg_id: int, user: dict, scope: str, deps) -> dict:
    result = {"generated_awg15": 0, "generated_awg31": 0, "generated_happ": 0, "removed_awg": 0}
    if scope in {"all", "awg"}:
        _require_awg_available(deps)
        clients = await Database.get_user_clients(tg_id)
        from handlers._keys.reset import _remove_all_awg_peers
        # A confirmed removal failure aborts before database deactivation or
        # token rotation. Successful removals on other nodes cannot be undone.
        await _remove_all_awg_peers(tg_id, deps=deps)
        for client_type in ("wireguard", "wireguard31"):
            if not await Database.deactivate_user_clients(tg_id, client_type):
                raise RuntimeError("awg client deactivation failed")
        result["removed_awg"] = sum(c.get("type") in {"wireguard", "wireguard31"} for c in clients)
        result.update(await _ensure_awg(tg_id, user.get("username") or f"user_{tg_id}", deps))
    if scope in {"all", "happ"}:
        token = await Database.regenerate_sub_token(tg_id)
        if not token:
            raise RuntimeError("subscription token rotation failed")
        for client_type in ("hysteria", "multi"):
            if not await Database.deactivate_user_clients(tg_id, client_type):
                raise RuntimeError("happ client deactivation failed")
        await Database.execute("DELETE FROM happ_devices WHERE tg_id=$1", tg_id)
        await Database.execute("DELETE FROM deytt_app_devices WHERE tg_id=$1", tg_id)
        result["generated_happ"] = await _ensure_happ(tg_id, token, deps)
        if not await deps._sync_xray_clients():
            raise RuntimeError("client sync failed")
    await Database.log_action(tg_id, "keys_reset", f"miniapp:{scope}")
    return result


async def _handle(request: web.Request, bot, *, reset: bool) -> web.Response:
    expected = (MINIAPP_INTERNAL_TOKEN or "").strip()
    provided = (request.headers.get("X-Miniapp-Token") or "").strip()
    if not expected or not secrets.compare_digest(provided.encode(), expected.encode()):
        return web.json_response({"ok": False, "error": "forbidden"}, status=403)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "bad_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": "bad_json"}, status=400)
    raw_owner = body.get("tg_id")
    if isinstance(raw_owner, bool) or not isinstance(raw_owner, (int, str)):
        raw_owner = 0
    try:
        tg_id = int(raw_owner)
    except (TypeError, ValueError):
        tg_id = 0
    if tg_id <= 0 or tg_id > 2**63 - 1:
        return web.json_response({"ok": False, "error": "bad_tg_id"}, status=400)
    scope = body.get("scope", "all")
    if reset and (not isinstance(scope, str) or scope not in SCOPES):
        return web.json_response({"ok": False, "error": "bad_scope"}, status=400)
    try:
        async with owner_key_operation(tg_id):
            user = await _require_user(tg_id, bot)
            deps = _key_service()
            result = await _reset(tg_id, user, scope, deps) if reset else await _generate(tg_id, user, deps)
        return web.json_response({"ok": True, **result})
    except OwnerKeysBusy:
        return web.json_response({"ok": False, "error": "keys_busy"}, status=429)
    except KeysBridgeError as error:
        return web.json_response({"ok": False, "error": error.code}, status=error.status)
    except Exception as error:
        # Helper errors may embed profiles, tokens, or peer addresses. Log only
        # the exception class and operation; never stringify an upstream error.
        logger.error("[KEYS] miniapp %s failed: %s", "reset" if reset else "generate", type(error).__name__)
        return web.json_response({"ok": False, "error": "keys_unavailable"}, status=502)


async def handle_miniapp_keys_generate(request: web.Request, bot) -> web.Response:
    return await _handle(request, bot, reset=False)


async def handle_miniapp_keys_reset(request: web.Request, bot) -> web.Response:
    return await _handle(request, bot, reset=True)
