"""Owner controls in the private Telegram support group."""

import asyncio
from hashlib import sha256
from html import escape
import os

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMIN_TG_ID
from utils.admin_client import AdminPanelError, _request


router = Router(name="telegram_operations")
CHAT_ID = int(os.getenv("DEYTT_OPS_CHAT_ID", "0"))
ADMIN_URL = os.getenv("DEYTT_OPS_ADMIN_URL", "https://deytt.space/admin").rstrip("/")
PATH = "/admin/api/internal/telegram-operations"
TITLE = "<b>deytt./vpn · центр управления</b>"
STATES = {"ok": "🟢", "error": "🔴", "warning": "🟡", "stale": "⚪", "pending": "⚪"}
INCIDENTS = {"open": "открыт", "taken": "в работе", "closed": "закрыт"}
refresh_lock = asyncio.Lock()
view_revision = 0


def _owner(chat_id, user_id):
    return bool(CHAT_ID < 0 and ADMIN_TG_ID and chat_id == CHAT_ID and user_id == ADMIN_TG_ID)


def _button(text, action):
    return InlineKeyboardButton(text=text, callback_data=f"ops:{action}")


def _link(text, path):
    return InlineKeyboardButton(text=text, url=ADMIN_URL + path)


def _route_key(route):
    return sha256(route["id"].encode()).hexdigest()[:12]


def _active(route):
    return route["state"] in {"error", "warning"}


def _route_line(route):
    latency = f" · {route['latency_ms']} мс" if route.get("latency_ms") is not None else ""
    age = f" · {int(route['age_seconds'])} с назад" if route.get("age_seconds") is not None else ""
    return f"{STATES.get(route['state'], '⚪')} {escape(route['label'])}{latency}{age}"


def _page(items, action, page, size):
    last = max(0, (len(items) - 1) // size)
    page = min(page, last)
    nav = []
    if page:
        nav.append(_button("‹ назад", f"{action}:{page - 1}"))
    if page < last:
        nav.append(_button("дальше ›", f"{action}:{page + 1}"))
    return items[page * size:(page + 1) * size], nav


def render(data, view="home", page=0, route=None, note=""):
    routes = data["routes"]
    failed = sorted((item for item in routes if _active(item)), key=lambda item: item.get("incident") == "closed")
    opened = sum(item.get("incident") != "closed" for item in failed)
    enabled = sum(item["state"] == "ok" for item in routes)
    missing = sum(item["state"] in {"stale", "pending"} for item in routes)
    buttons = []
    if view == "routes":
        visible, nav = _page(routes, "routes", page, 10)
        text = "<b>маршруты · probe-host</b>\n\n" + "\n".join(map(_route_line, visible))
        buttons = [[_button("дождаться нового замера", "fresh")]]
        if nav:
            buttons.append(nav)
    elif view == "issues":
        visible, nav = _page(failed, "issues", page, 7)
        text = (
            f"<b>инциденты · {opened} открыто</b>\n\n"
            "здесь видны маршруты, для которых монитор видит сбой. закрытие меняет статус разбора."
            if failed else "<b>инциденты</b>\n\nсвежих ошибок и предупреждений нет."
        )
        buttons = [[_button(f"{INCIDENTS[item.get('incident') or 'open']} · {item['label'][:52]}", f"route:{_route_key(item)}")]
                   for item in visible]
        if nav:
            buttons.append(nav)
        buttons.append([_button("обновить", "issues:0")])
    elif view == "route" and route:
        stage = route.get("incident") or "open"
        key = _route_key(route)
        text = "<b>карточка маршрута</b>\n\n" + _route_line(route)
        if _active(route):
            text += f"\nразбор · {INCIDENTS[stage]}"
            buttons = [[_button("взять в работу", f"mark:taken:{key}"), _button("закрыть", f"mark:closed:{key}")]]
            if stage != "open":
                buttons.append([_button("переоткрыть", f"mark:open:{key}")])
        buttons.append([_button("дождаться нового замера", f"fresh:{key}")])
        buttons.append([_button("‹ инциденты", "issues:0")])
    elif view == "support":
        numbers = ", ".join(f"#{int(ticket['id'])}" for ticket in data["tickets"])
        text = f"<b>заявки · {data['ticket_count']} открыто</b>\n\n" + (numbers or "открытых заявок нет.")
        buttons = [[_link("открыть очередь заявок", "/support")], [_button("обновить", "support")]]
    elif view == "settings":
        text = f"<b>мониторинг</b>\n\nинтервал probe-host · <b>{data['interval_seconds']} с</b>"
        buttons = [[_button(f"{seconds} с", f"interval:{seconds}") for seconds in (15, 30, 60)]]
    elif view == "admin":
        text = "<b>администрирование</b>\n\nсервисы, dns и данные клиентов открываются в админке."
        buttons = [
            [_link("серверы и dns", "/servers"), _link("пользователи", "/users")],
            [_link("платежи", "/payments"), _link("тарифы", "/tariffs")],
            [_link("рассылки", "/notifications"), _link("заявки", "/support")],
        ]
    else:
        text = (f"{TITLE}\n\n"
                f"🟢 маршруты · <b>{enabled}/{len(routes)}</b> в норме\n"
                f"🔴 инциденты · <b>{opened}</b> открыто\n"
                f"💬 заявки · <b>{data['ticket_count']}</b> открыто\n"
                f"◷ нет свежего замера · <b>{missing}</b>")
        buttons = [
            [_button("маршруты", "routes:0"), _button("инциденты", "issues:0")],
            [_button("заявки", "support"), _button("мониторинг", "settings")],
            [_button("администрирование", "admin"), _button("обновить", "home")],
        ]
        view = "home"
    if view != "home":
        buttons.append([_button("⌂ главное меню", "home")])
    return text + (f"\n\n<i>{escape(note)}</i>" if note else ""), InlineKeyboardMarkup(inline_keyboard=buttons)


async def _edit(message, text, markup):
    try:
        await message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


async def publish_panel(bot):
    if CHAT_ID >= 0 or not ADMIN_TG_ID:
        raise RuntimeError("operations group or owner is missing")
    text, markup = render(await _request("GET", PATH))
    chat = await bot.get_chat(CHAT_ID)
    if chat.title != "deytt./support/report" or chat.username:
        raise RuntimeError("unexpected operations group")
    pinned = chat.pinned_message
    owner_bot = await bot.get_me()
    if (pinned and pinned.from_user and pinned.from_user.id == owner_bot.id and pinned.reply_markup
            and any((button.callback_data or "").startswith("ops:")
                    for row in pinned.reply_markup.inline_keyboard for button in row)):
        await _edit(pinned.as_(bot), text, markup)
        return pinned.message_id
    message = await bot.send_message(CHAT_ID, text, parse_mode="HTML", reply_markup=markup)
    await bot.pin_chat_message(CHAT_ID, message.message_id, disable_notification=True)
    return message.message_id


@router.message(F.chat.id == CHAT_ID, Command("ops"))
async def open_panel(message: Message):
    if _owner(message.chat.id, message.from_user.id if message.from_user else None):
        await publish_panel(message.bot)


@router.callback_query(F.data.startswith("ops:"))
async def control_panel(callback: CallbackQuery):
    global view_revision
    message = callback.message
    if not isinstance(message, Message) or not _owner(message.chat.id, callback.from_user.id):
        await callback.answer("панель доступна владельцу в группе отчётов", show_alert=True)
        return
    _, action, *args = callback.data.split(":")
    if action not in {"home", "routes", "issues", "route", "mark", "fresh", "support", "settings", "interval", "admin"}:
        await callback.answer("кнопка устарела", show_alert=True)
        return
    view_revision += 1
    revision = view_revision
    await callback.answer("жду новый замер с probe-host" if action == "fresh" else None)
    try:
        data = await _request("GET", PATH)
        route = next((item for item in data["routes"] if args and _route_key(item) == args[-1]), None)
        note = ""
        if action == "mark" and len(args) == 2 and args[0] in INCIDENTS and route:
            await _request("POST", PATH + "/incident", json_body={"target": route["id"], "state": args[0]})
            route["incident"] = args[0]
            action = "route"
        elif action == "interval" and args in (["15"], ["30"], ["60"]):
            result = await _request("POST", PATH + "/interval", json_body={"seconds": int(args[0])})
            data["interval_seconds"] = result["seconds"]
            action, note = "settings", "интервал сохранён"
        elif action == "fresh":
            action = "route" if route else "routes"
            initial = {item["id"]: item["observed_at"] for item in ([route] if route else data["routes"])}
            note = "замер ещё не пришёл. попробуй обновить статус позже."
            if not refresh_lock.locked():
                async with refresh_lock:
                    for _ in range(8):
                        await asyncio.sleep(4)
                        if revision != view_revision:
                            return
                        data = await _request("GET", PATH)
                        if any(item["id"] in initial and item["observed_at"] and item["observed_at"] != initial[item["id"]]
                               for item in data["routes"]):
                            if route:
                                route = next(item for item in data["routes"] if item["id"] == route["id"])
                            note = "получен новый замер с probe-host"
                            break
            else:
                note = "ожидание замера уже запущено"
        page = int(args[0]) if action in {"routes", "issues"} and args and args[0].isdigit() else 0
        if revision == view_revision:
            await _edit(message, *render(data, view=action, page=page, route=route, note=note))
    except (AdminPanelError, TelegramBadRequest):
        if revision == view_revision:
            await _edit(message, f"{TITLE}\n\nне удалось обновить панель. попробуй ещё раз.",
                        InlineKeyboardMarkup(inline_keyboard=[[_button("⌂ главное меню", "home")]]))
