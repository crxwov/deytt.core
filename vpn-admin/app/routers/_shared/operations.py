"""Identity, telemetry, rate limiting and background operational helpers."""

import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from app.client_identity import (
    extract_host_from_addr as _identity_extract_host_from_addr,
    extract_hysteria_sub_token as _identity_extract_hysteria_sub_token,
    hysteria_client_id_matches as _identity_hysteria_client_id_matches,
)
from app.database import db
from app.logging_config import get_logger
from app.usage_tracker import normalize_public_ip

logger = get_logger("routers")
rate_limits = defaultdict(list)
_rate_limit_periods: dict[tuple[str, str], int] = {}


def _extract_hysteria_sub_token(config: str) -> str:
    """Извлекает токен из сохранённого JSON-конфига без вывода секрета в лог."""
    return _identity_extract_hysteria_sub_token(config)


def _hysteria_client_id_matches(
    hysteria_client_id: str,
    *,
    client_db_id: int,
    client_name: str,
    config: str,
    tg_username: str = "",
) -> bool:
    """Сопоставляет id из Hysteria Traffic API с клиентом в БД."""
    return _identity_hysteria_client_id_matches(
        hysteria_client_id,
        client_db_id=client_db_id,
        client_name=client_name,
        config=config,
        tg_username=tg_username,
    )


def _extract_host_from_addr(addr: str) -> str:
    """Возвращает host из addr формата ip:port, [ipv6]:port или plain host."""
    return _identity_extract_host_from_addr(addr)


async def _remember_hysteria_client_ip(d, client_db_id: int, addr: str) -> None:
    """No-op: VPN client IP persistence is disabled under the no-log policy."""
    return


_MAX_RATE_LIMIT_KEYS = 10_000
_last_rate_limit_cleanup = 0.0


def _cleanup_rate_limits():
    """Drop entries that have outlived their configured window."""
    global _last_rate_limit_cleanup
    now = time.time()
    _last_rate_limit_cleanup = now
    stale_keys = [
        key for key, hits in rate_limits.items()
        if not hits or now - max(hits) > _rate_limit_periods.get(key, 600)
    ]
    for k in stale_keys:
        del rate_limits[k]
        _rate_limit_periods.pop(k, None)
    if len(rate_limits) > _MAX_RATE_LIMIT_KEYS:
        oldest = sorted(
            rate_limits.items(),
            key=lambda item: max(item[1]) if item[1] else 0.0,
        )[: len(rate_limits) - _MAX_RATE_LIMIT_KEYS]
        for k, _ in oldest:
            del rate_limits[k]
            _rate_limit_periods.pop(k, None)


def check_rate_limit(ip: str, endpoint: str, limit: int = 5, period: int = 300) -> bool:
    now = time.time()
    key = (ip, endpoint)
    _rate_limit_periods[key] = period
    # Throttle full cleanup scans to at most once every 30s unless over capacity.
    if len(rate_limits) > _MAX_RATE_LIMIT_KEYS or (
        len(rate_limits) > 100 and now - _last_rate_limit_cleanup >= 30.0
    ):
        _cleanup_rate_limits()
    rate_limits[key] = [t for t in rate_limits[key] if now - t < period]
    if len(rate_limits[key]) >= limit:
        return False
    rate_limits[key].append(now)
    return True


def parse_hs_time(last_seen: str) -> int:
    if last_seen == "active":
        return 0
    if last_seen == "never":
        return 999999
    unit_seconds = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
    parts = re.findall(
        r"(\d+)\s*(second|minute|hour|day)s?", str(last_seen), re.IGNORECASE
    )
    if parts:
        return sum(int(value) * unit_seconds[unit.lower()] for value, unit in parts)
    try:
        seen_at = datetime.fromisoformat(str(last_seen).replace("Z", "+00:00"))
        now = datetime.now(seen_at.tzinfo) if seen_at.tzinfo else datetime.now()
        return max(0, int((now - seen_at).total_seconds()))
    except (TypeError, ValueError):
        pass
    return 999999


def client_activity_sort_key(client: dict) -> tuple[bool, int]:
    """Keep online clients first and newest activity first within each group."""
    return (not bool(client.get("active")), int(client.get("hs_time", 999999)))


ACTION_LABELS = {
    "start": "запустил бота",
    "/start": "запустил бота",
    "onboarding_completed": "завершил первичную настройку",
    "subscription_paid": "оплатил подписку",
    "keys_created": "создал ключи доступа",
    "keys_reset": "сбросил ключи доступа",
    "language_changed": "сменил язык",
    "support_user_message": "написал в поддержку",
    "admin_blocked": "заблокирован администратором",
    "admin_unblocked": "разблокирован администратором",
    "existing_key_attached": "администратор привязал существующий ключ",
    "PAYMENT_SUCCESS": "оплатил подписку",
    "BUY_CLICKED": "выбрал тариф",
    "NO_SUBSCRIPTION_CHOICE": "отказался от подписки",
    "VIEW_SUBSCRIPTION": "открыл подписку",
    "SUBSCRIPTION_CONFIRMED": "подтвердил подписку",
    "CHANGE_LANG_REQUEST": "открыл выбор языка",
    "COMMAND": "выполнил команду",
    "AWG_GENERATION_START": "начал создание AmneziaWG-ключа",
    "HYSTERIA_GENERATION_START": "начал создание Hysteria-ключа",
    "AWG_KEY_ACTIVATED": "активировал AmneziaWG-ключ",
    "HYSTERIA_KEY_ACTIVATED": "активировал Hysteria-ключ",
    "VLESS_KEY_ACTIVATED": "активировал VLESS-ключ",
    "message": "отправил сообщение боту",
    "callback": "нажал кнопку в боте",
}

CALLBACK_LABELS = {
    "onboarding_check": "подтвердил ознакомление",
    "onboarding_skip": "пропустил ознакомление",
    "forget_me_confirm": "подтвердил удаление профиля",
    "forget_me_cancel": "отменил удаление профиля",
    "menu_subscription": "открыл подписку",
    "menu_referral": "открыл реферальную программу",
    "menu_keys": "открыл ключи",
    "menu_promo": "открыл промокод",
    "menu_help": "открыл помощь",
    "menu_language": "открыл выбор языка",
    "menu_support": "открыл поддержку",
    "menu_ticket": "создал обращение в поддержку",
    "buy_": "выбрал тариф",
    "pay_stars_": "выбрал оплату Stars",
    "pay_cards_": "выбрал оплату картой",
    "custom_adjust_": "изменил параметры тарифа",
    "custom_confirm": "подтвердил индивидуальный тариф",
    "custom_noop": "просмотрел параметры тарифа",
    "keys_generate": "запросил создание ключей",
    "keys_manage_hysteria": "открыл управление Hysteria",
    "keys_manage_awg": "открыл управление AmneziaWG",
    "keys_who_connected": "открыл подключённые устройства",
    "keys_manage_": "открыл управление протоколом",
    "keys_reset": "подтвердил сброс ключей",
    "keys_reset_confirm": "открыл подтверждение сброса ключей",
    "keys_reset_hysteria": "выбрал сброс Hysteria-ключа",
    "keys_reset_awg": "выбрал сброс AmneziaWG-ключа",
    "instruction_hysteria": "открыл инструкцию Hysteria",
    "instruction_awg": "открыл инструкцию AmneziaWG",
    "help_": "открыл раздел помощи",
    "support_yes": "подтвердил обращение в поддержку",
    "support_send_survey": "отправил опрос поддержки",
    "back_support_confirm": "вернулся к подтверждению обращения",
    "ticket_send": "отправил обращение в поддержку",
    "ticket_close": "закрыл обращение в поддержку",
    "ticket_": "перешёл по шагу обращения",
    "survey_": "ответил в опросе поддержки",
    "lang_": "выбрал язык",
    "back_": "вернулся назад",
}


def _callback_label(payload: str) -> str:
    value = str(payload or "")
    if value.startswith("кнопка: "):
        return value.removeprefix("кнопка: ").strip()
    if value.startswith("[callback"):
        return "исторический клик"
    for prefix, label in CALLBACK_LABELS.items():
        if value.startswith(prefix):
            return label
    return "действие в боте"


def _safe_action_detail(action_type: str, payload: str | None) -> str:
    value = str(payload or "").strip()
    if not value:
        return ""
    if action_type == "callback":
        if value.startswith("[callback"):
            return "название кнопки не сохранилось в старом формате"
        return _callback_label(value)
    if value.startswith("[text length="):
        return "текстовое сообщение"
    if value.startswith("[caption length="):
        return "сообщение с подписью"
    if value == "[media]":
        return "медиафайл"
    if action_type == "subscription_paid":
        return f"тариф: {value[:40]}"
    if action_type == "language_changed":
        return f"язык: {value[:12]}"
    if action_type == "keys_reset":
        return f"раздел: {value[:24]}"
    if action_type == "support_user_message" and value.isdigit():
        return f"обращение №{value}"
    if action_type == "existing_key_attached":
        match = re.search(r"(?:^|;\s*)name=([^;]+)", value)
        return f"ключ: {match.group(1)[:60]}" if match else "ключ привязан"
    return "дополнительные технические данные скрыты"


def describe_user_action(action_type: str, payload: str | None = "") -> dict:
    """Convert stored event names into safe, readable admin-facing copy."""
    action = str(action_type or "unknown")
    label = ACTION_LABELS.get(action)
    detail = _safe_action_detail(action, payload)
    if not label:
        label = "событие системы"
    category = "system"
    if action in {"subscription_paid"} or action.startswith("pay_"):
        category = "payment"
    elif "key" in action or "keys" in action or "generation" in action:
        category = "access"
    elif action in {"callback", "message", "start", "/start", "onboarding_completed", "language_changed"}:
        category = "navigation"
    elif "support" in action or action.startswith("ticket"):
        category = "support"
    return {"label": label, "detail": detail, "category": category}


def format_log_event(row, username: str = "") -> dict:
    """Return one redacted, template-ready audit event."""
    if isinstance(row, dict):
        tg_id = row.get("tg_id")
        action_type = row.get("action_type", row.get("action", "unknown"))
        payload = row.get("payload", row.get("details", ""))
        timestamp = row.get("timestamp")
    else:
        tg_id, action_type, payload, timestamp = row
    description = describe_user_action(action_type, payload)
    return {
        "tg_id": tg_id,
        "username": f"@{username.lstrip('@')}" if username else "пользователь без username",
        "action_type": action_type,
        "label": description["label"],
        "detail": description["detail"],
        "category": description["category"],
        "timestamp": timestamp,
        "time": timestamp.strftime("%d.%m.%Y, %H:%M") if hasattr(timestamp, "strftime") else str(timestamp or "—"),
    }


def analyze_user_journey(logs: list) -> dict:
    if not logs:
        return {
            "stage": "нет данных",
            "description": "Действия в боте ещё не зафиксированы.",
            "latest_action": "нет событий",
        }

    recent_actions = [
        log.get("action_type", log.get("action", "")) if isinstance(log, dict) else log[1]
        for log in logs[:15]
    ]
    latest_action = recent_actions[0]
    actions_set = set(recent_actions)

    if actions_set & {"keys_created", "AWG_KEY_ACTIVATED", "HYSTERIA_KEY_ACTIVATED", "VLESS_KEY_ACTIVATED"}:
        stage, description = "ключи выданы", "Пользователь завершил настройку доступа."
    elif "subscription_paid" in actions_set:
        stage, description = "подписка оплачена", "Доступ был оплачен; проверьте выдачу ключей ниже."
    elif actions_set & {"buy_clicked", "BUY_CLICKED", "NO_SUBSCRIPTION_CHOICE"} or latest_action == "callback":
        stage, description = "изучает доступ", "Пользователь взаимодействовал с меню подписки или кнопками бота."
    elif latest_action in {"/start", "start", "COMMAND"}:
        stage, description = "первый запуск", "Пользователь запустил бота, но дальнейших действий ещё нет."
    else:
        stage, description = "нужна проверка", "Последнее событие не даёт надёжно определить этап."
    return {
        "stage": stage,
        "description": description,
        "latest_action": describe_user_action(latest_action).get("label", latest_action),
    }


def trigger_xray_sync() -> bool:
    """Запускает sync_xray_clients.py в фоне и сообщает, удалось ли стартовать."""
    script = Path(__file__).resolve().parents[2] / "scripts" / "sync_xray_clients.py"
    if not script.is_file():
        logger.error("[XRAY SYNC] Script is missing: %s", script)
        return False
    try:
        subprocess.Popen(
            [sys.executable, str(script)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        logger.error("[XRAY SYNC] Could not start: %s", exc)
        return False
    return True


async def send_single_window_notification(tg_id: int, text: str) -> bool:
    """Отправляет уведомление и синхронизирует one-message состояние с ботом."""
    bot_token = os.environ.get("BOT_TOKEN", "")
    if not bot_token:
        return False

    import aiohttp

    async with db.connect() as d:
        row = await (await d.execute(
            "SELECT last_bot_message_id FROM tg_users WHERE tg_id=?",
            (tg_id,),
        )).fetchone()
        previous_message_id = row[0] if row else None

    timeout = aiohttp.ClientTimeout(total=5)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        if previous_message_id:
            try:
                async with session.post(
                    f"https://api.telegram.org/bot{bot_token}/deleteMessage",
                    json={"chat_id": tg_id, "message_id": previous_message_id},
                ):
                    pass
            except aiohttp.ClientError as error:
                logger.warning("[USERS] Could not delete previous bot message: %s", error)

        async with session.post(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            json={"chat_id": tg_id, "text": text},
        ) as response:
            if response.status != 200:
                logger.warning(
                    "[USERS] Telegram notification failed for tg_id=%d: status=%d",
                    tg_id,
                    response.status,
                )
                return False
            payload = await response.json()

    message_id = payload.get("result", {}).get("message_id")
    if not message_id:
        return False
    async with db.connect() as d:
        await d.execute(
            "UPDATE tg_users SET last_bot_message_id=? WHERE tg_id=?",
            (message_id, tg_id),
        )
        await d.commit()
    return True


async def _server_record(server_id: int):
    async with db.connect() as d:
        return await (await d.execute(
            "SELECT id, COALESCE(name, region, host), host, domain, region, "
            "provisioning_status, provisioning_step, last_error, provisioned_at, "
            "ssh_user, ssh_port, role, ssh_fingerprint FROM servers WHERE id=?",
            (server_id,),
        )).fetchone()


def _server_control_record(row):
    if not row:
        return None
    return {
        "id": row[0], "name": row[1], "host": row[2], "domain": row[3],
        "region": row[4], "status": row[5] or "ready", "step": row[6] or "",
        "error": row[7] or "", "provisioned_at": row[8],
        "ssh_user": row[9] or "root", "ssh_port": row[10] or 22,
        "role": row[11] or "data-plane", "ssh_fingerprint": row[12] or "",
    }
