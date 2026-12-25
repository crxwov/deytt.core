# `uebot/handlers/`

Aiogram 3 router modules and compatibility facades for `uebot`.

## Structure

- `auth.py` → `_auth/` (`start.py`, `onboarding.py`, `legal.py`, `forget_me.py`, `payment_support.py`)
- `subscription.py` → `_subscription/` (`tariffs.py`, `custom_plan.py`, `buy.py`, `pricing.py`, `helpers.py`, `stars.py`, `platega.py`, `grants.py`, `promo.py`, `referral.py`)
- `menu.py` → `_menu/` (`common.py`, `help.py`, `language.py`, `settings.py`, `tickets.py`, `traffic.py`)
- `keys.py` → `_keys/` (`happ.py`, `awg.py`, `reset.py`, `callbacks/{generate,manage,proxy,show,who_connected}.py`)
- `support.py` → `_support/` (`tickets.py`, `survey.py`, `relay.py`, `group.py`)
- `poll.py` — device acknowledgments (`dev_ack`, `dev_block`, `dev_keep`) and usage feedback polls
- `telegram_operations.py` — `/ops` incident and check-interval controls in the operations chat
- `admin.py` — admin block/unblock callbacks and update broadcast commands

## Conventions

- Handlers execute after `channel_subscription_middleware`, `GlobalErrorHandler`, `LoggingMiddleware`, and `RateLimitMiddleware` (`bot.py`).
- All user-visible screens should go through `MessageManager` (`utils/message_manager/`) to preserve single-window UX, and escape untrusted strings with `html.escape()`.
- Database calls use `Database` (`database.py` composing `_database/*`) with parameterized asyncpg queries (`$1`, `$2`, ...).
