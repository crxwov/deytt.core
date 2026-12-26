# -*- coding: utf-8 -*-
"""Команда /start: регистрация пользователя и реферальные награды."""

import logging
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timezone

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from config import BOT_TOKEN, REQUIRED_CHANNEL_ID, REQUIRED_CHANNEL_URL, TRIAL_DAYS
from database import Database
from handlers.menu import show_main_menu
from keyboards import back_kb
from locales import t
from middlewares.channel_subscription_middleware import ensure_required_channel_member
from utils.message_manager import MessageManager

router = Router(name="auth_start")
REFERRAL_PREFIX = "ref_"
REFERRAL_REWARD_DAYS = 3
logger = logging.getLogger(__name__)
_MOBILE_PAIR_PAYLOAD_RE = re.compile(r"^(app|web)_([A-Za-z0-9_-]{24,64})$")
_SOURCE_TAG_RE = re.compile(r"^(?:ad|src)_[A-Za-z0-9_-]{1,44}$", re.IGNORECASE)
_MOBILE_PAIR_CODE_CONTEXT = b"deytt-mobile-pair:v1:"

# _show_main_menu удалена — используется универсальная show_main_menu из handlers.menu


def _parse_referrer_tg_id(text: str | None, invitee_tg_id: int) -> int | None:
    parts = (text or "").strip().split(maxsplit=1)
    if len(parts) != 2 or not parts[1].startswith(REFERRAL_PREFIX):
        return None
    raw_id = parts[1].removeprefix(REFERRAL_PREFIX)
    if not raw_id.isascii() or not raw_id.isdecimal():
        return None
    referrer_tg_id = int(raw_id)
    return referrer_tg_id if referrer_tg_id > 0 and referrer_tg_id != invitee_tg_id else None


def _parse_source_tag(text: str | None) -> str | None:
    parts = (text or "").strip().split(maxsplit=1)
    if len(parts) != 2:
        return None
    tag = parts[1].strip()
    return tag.lower() if _SOURCE_TAG_RE.fullmatch(tag) else None


def _parse_mobile_pair_payload(text: str | None) -> tuple[str, str] | None:
    parts = (text or "").strip().split(maxsplit=1)
    if len(parts) != 2:
        return None
    match = _MOBILE_PAIR_PAYLOAD_RE.fullmatch(parts[1])
    if not match:
        return None
    return match.group(1), match.group(2)


def _parse_mobile_pair_challenge(text: str | None) -> str | None:
    res = _parse_mobile_pair_payload(text)
    return res[1] if res else None


def _mobile_pair_code_digest(challenge: str, code: str) -> str:
    message = _MOBILE_PAIR_CODE_CONTEXT + challenge.encode("ascii") + b":" + code.encode("ascii")
    return hmac.new(BOT_TOKEN.encode("utf-8"), message, hashlib.sha256).hexdigest()


async def _handle_mobile_pair(message: Message, tg_id: int, username: str) -> None:
    parsed = _parse_mobile_pair_payload(getattr(message, "text", None))
    if parsed is None:
        return
    flow, challenge = parsed

    # Security B3: привязка приложения и выдача OTP допустимы только в личном диалоге с ботом.
    # В групповых чатах challenge не биндится и код ни в коем случае не отправляется.
    chat = getattr(message, "chat", None)
    chat_type = getattr(chat, "type", None)
    chat_id = getattr(chat, "id", None)
    is_private = (chat_type == "private") or (chat_type is None and chat_id == tg_id)
    if not is_private:
        logger.warning(
            "[MOBILE-PAIR] rejected pairing attempt from non-private chat type=%s chat_id=%s user=%s",
            chat_type, chat_id, tg_id,
        )
        if hasattr(message, "reply"):
            await message.reply(
                "Привязка возможна только в личном диалоге с ботом."
            )
        elif hasattr(message, "answer"):
            await message.answer(
                "Привязка возможна только в личном диалоге с ботом."
            )
        return

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    challenge_hash = hashlib.sha256(challenge.encode("ascii")).hexdigest()

    if flow == "app":
        # Match the API's derivation so the cabinet and Telegram show the same PIN.
        signature = hmac.digest(
            BOT_TOKEN.encode(), b"deytt-mobile-pair:otp:" + challenge_hash.encode("ascii"), "sha256"
        )
        code = f"{int.from_bytes(signature, 'big') % 1_000_000:06d}"
        code_hash = "v2" + _mobile_pair_code_digest(challenge_hash, code)[:62]
    else:
        code = f"{secrets.randbelow(1_000_000):06d}"
        code_hash = _mobile_pair_code_digest(challenge, code)
    username_hint = username.lower()
    issued = await Database.fetchrow(
        "UPDATE tg_mobile_pair_challenges SET tg_id=$2, tg_username=$3, "
        "code_hash=$4, sent_at=$5 WHERE challenge_hash=$1 "
        "AND consumed_at IS NULL AND expires_at > $5 AND failed_attempts < 5 "
        "AND ((sent_at IS NULL AND (username_hint IS NULL OR username_hint = '' OR username_hint=$6)) "
        "OR ($7 AND tg_id=$2 AND code_hash=$4)) "
        "RETURNING challenge_hash",
        challenge_hash,
        tg_id,
        username_hint,
        code_hash,
        now,
        username_hint,
        flow == "app",
    )
    if not issued:
        await message.answer(
            "Эта ссылка для привязки уже истекла или не подходит. Вернись в приложение и запроси новую."
        )
        return
    await message.answer(
        "код для подтверждения входа:\n"
        f"<code>{code}</code>\n"
        "он действует 5 минут. никому его не пересылай."
    )


_send_mobile_pair_code = _handle_mobile_pair


async def _send_referral_reward_notifications(bot, invitee_tg_id: int, inviter_tg_id: int, invitee_lang: str) -> None:
    inviter = await Database.get_user(inviter_tg_id)
    inviter_lang = inviter.get("lang", "ru") if inviter else "ru"
    for recipient_tg_id, lang, key in (
        (invitee_tg_id, invitee_lang, "referral_reward_invitee"),
        (inviter_tg_id, inviter_lang, "referral_reward_inviter"),
    ):
        try:
            await bot.send_message(
                recipient_tg_id, t(lang, key, days=REFERRAL_REWARD_DAYS), parse_mode="HTML"
            )
        except TelegramAPIError as error:
            logger.warning("[REFERRAL] notification failed for %s: %s", recipient_tg_id, error)


@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    """Обработчик /start: открывает публичное меню без бесплатного доступа."""
    tg_id = message.from_user.id
    username = message.from_user.username or "user"
    first_name = message.from_user.first_name or username
    
    user_data = await Database.get_user(tg_id)
    lang = user_data.get("lang", "ru") if user_data else "ru"
    
    if await Database.is_blocked(tg_id):
        await MessageManager.send_or_edit(
            message.bot, message.chat.id,
            t(lang, "auth_blocked"),
            reply_markup=back_kb("back_main"),
            banner_name="menu",
        )
        return

    referrer_tg_id = _parse_referrer_tg_id(getattr(message, "text", None), tg_id)
    await Database.ensure_sales_user(tg_id, username, first_name, referrer_tg_id)
    source_tag = _parse_source_tag(getattr(message, "text", None))
    if source_tag:
        await Database.log_action(tg_id, "start_source", source_tag)
    await _send_mobile_pair_code(message, tg_id, username)
    await state.clear()
    is_member = await ensure_required_channel_member(
        message.bot,
        tg_id,
        message.chat.id,
        lang,
        channel_id=REQUIRED_CHANNEL_ID,
        channel_url=REQUIRED_CHANNEL_URL,
        refresh_requested=True,
    )
    if not is_member:
        return
    await _finish_start_onboarding(message.bot, message.chat.id, tg_id, username, referrer_tg_id, getattr(message, "text", None))


async def _finish_start_onboarding(
    bot,
    chat_id: int,
    tg_id: int,
    username: str,
    referrer_tg_id: int | None = None,
    raw_text: str | None = None,
) -> None:
    rewarded_by = await Database.reward_referral_on_join(tg_id, REFERRAL_REWARD_DAYS)
    logger.info(
        "[REFERRAL] start payload_present=%s valid_referrer=%s reward_applied=%s",
        bool(raw_text and " " in raw_text.strip()),
        referrer_tg_id is not None,
        rewarded_by is not None,
    )
    user_data = await Database.get_user(tg_id)
    lang = user_data.get("lang", "ru") if user_data else "ru"

    trial_activated = False
    if not rewarded_by:
        current_access = (user_data or {}).get("access_type")
        trial_used = (user_data or {}).get("trial_used_at")
        if current_access in ("none", None) and not trial_used:
            trial_activated = await Database.activate_trial(tg_id, TRIAL_DAYS)
            if trial_activated:
                user_data = await Database.get_user(tg_id)

    if not user_data or not user_data.get("onboarding_completed_at"):
        await Database.mark_onboarding_completed(tg_id)
    await show_main_menu(bot, chat_id, tg_id, username)
    if rewarded_by:
        await _send_referral_reward_notifications(bot, tg_id, rewarded_by, lang)
    elif trial_activated:
        trial_text = (
            "вам подключен пробный период на 1 день. приятного пользования."
            if TRIAL_DAYS == 1
            else f"вам подключен пробный период на {TRIAL_DAYS} дн. приятного пользования."
        )
        try:
            await bot.send_message(
                chat_id,
                trial_text,
            )
        except Exception as exc:
            logger.warning("[TRIAL] notification failed for %s: %s", tg_id, exc)
    await Database.log_action(tg_id, "start")
