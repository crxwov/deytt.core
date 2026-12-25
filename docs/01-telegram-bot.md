# Telegram Bot (`uebot`)

## Overview

`uebot` is the customer-facing and operations Telegram bot for `deytt./vpn`, built with **aiogram 3** (`MemoryStorage` FSM), **asyncpg** (shared PostgreSQL `vpn_db`), and an embedded **aiohttp** HTTP server on loopback (`127.0.0.1:8091` by default) that handles Platega webhooks and internal checkout/key bridges from `vpn-admin`.

The bot enforces a **single-window UX** via `MessageManager` (`uebot/utils/message_manager/`), persisting `last_bot_message_id` in `tg_users` so navigation, animations, config file sends, and admin replies replace or edit the single tracked window without cluttering chat history.

## Directory Structure

```text
uebot/
├── bot.py                                  # Entrypoint, middleware chain, background loops, aiohttp :8091
├── config.py                               # Env config, AWG catalogs, tariff catalog imports
├── database.py                             # Database facade composing _database/* mixins
├── awg_config.py                           # AWG 1.5 / 3.1 parameters and config generation
├── tariff_catalog.py                       # Preset & 1..30 custom plan pricing (synced with vpn-admin)
├── states.py                               # FSM state groups
├── _database/                              # core, users, clients, support, subscriptions, promos, referrals, notifications
├── handlers/
│   ├── auth.py                             # Re-exports _auth/* (/start, onboarding, legal, /forget_me, /paysupport)
│   ├── subscription.py                     # Re-exports _subscription/* (tariffs, custom plan, Stars, Platega, promo, referral, grants)
│   ├── menu.py                             # Re-exports _menu/* (main menu, help, language, settings, tickets, traffic)
│   ├── keys.py                             # Re-exports _keys/* (Happ, AWG 1.5/3.1, MTProxy, device list, reset, who connected)
│   ├── support.py                          # Re-exports _support/* (tickets, survey, support group relay)
│   ├── poll.py                             # Post-usage/device feedback polls & device ack/block actions
│   ├── telegram_operations.py              # /ops incident & check-interval controls in ops chat
│   └── admin.py                            # Admin block/unblock callbacks and update broadcast commands
├── keyboards/                              # Modular inline keyboard builders
├── locales/_catalogs/                      # 4 languages: ru, en, uk, kk + completeness checks
├── middlewares/
│   ├── channel_subscription_middleware.py  # Required channel membership gate (before handlers)
│   ├── error_handler_middleware.py         # GlobalErrorHandler (outermost middleware)
│   ├── logging_middleware.py               # Logs actions to user_actions with masked secrets
│   └── rate_limit_middleware.py            # Shared per-user rate limit (60 updates/minute)
├── payments/
│   ├── platega.py                          # Platega API client & callback signature verification
│   ├── miniapp_checkout.py                 # Loopback /internal/miniapp/platega-checkout
│   └── miniapp_keys.py                     # Loopback /internal/miniapp/keys/{generate,reset}
├── services/
│   ├── email_service.py                    # Email verification OTP sending (Resend / SMTP)
│   ├── notifications.py                    # Background subscription/trial expiry notifications
│   └── update_broadcaster.py               # Targeted update announcements
├── scripts/
│   └── reconcile_standard_awg.py           # Reconciles standard AWG peers
└── utils/                                  # admin_client, crypto, key_operations, traffic_format, validators, message_manager/
```

## Runtime Lifecycle (`bot.py`)

1. Validates `REQUIRED_CHANNEL_ID` / `REQUIRED_CHANNEL_URL` and verifies bot channel admin rights (`verify_bot_channel_admin`).
2. Connects to PostgreSQL and runs idempotent migrations (`Database.ensure_migrated()`).
3. Starts two background tasks (`60s` interval):
   - `reconcile_loop()`: reconciles Platega reversals (`reconcile_platega_reversals`) and queued proxy grants (`reconcile_proxy_grants`).
   - `notifications_loop()`: runs `run_notification_cycle(bot)` for expiry/trial reminders.
4. Registers middlewares in order:
   - Required channel subscription gate
   - `GlobalErrorHandler`
   - `LoggingMiddleware`
   - `RateLimitMiddleware(max_per_minute=60)` shared across `message` and `callback_query`
5. Includes routers (with `auth_router` first to handle `/start`) and starts the aiohttp callback server:
   - `POST /payments/platega/callback` — Platega payment webhook
   - `POST /internal/miniapp/platega-checkout` — internal Platega checkout bridge for `vpn-admin`
   - `POST /internal/miniapp/keys/generate` & `POST /internal/miniapp/keys/reset` — serialized key lifecycle bridge for the web cabinet / Mini App

## Customer & Admin Flows

- **Onboarding & Account (`_auth/`, `_menu/settings.py`)**: Telegram-native onboarding via `/start` (no legacy `auth_hash` entry gate for new users; `auth_hash` column kept solely for historical records), required channel check, language selection (`ru`, `en`, `uk`, `kk`), banner theme selection (`theme1`–`theme3`), Gmail/email OTP linking & unlinking, legal docs (`/info`), `/paysupport`, and confirmed account deletion (`/forget_me`).
- **Subscriptions, Constructor & Billing (`_subscription/`)**:
  - Six presets (`start`, `plus`, `pro`, `family`, `max`, `ultra`) plus custom `1..30` device constructor (`/custom`, `buy_manual`), renewals, device upgrades, proxy-only (`deytt./mt`), and AWG/MTProxy add-ons. See [subscription-tariffs.md](subscription-tariffs.md).
  - Frozen `checkout_quotes` snapshots verified on Telegram Stars (`pre_checkout_query` + `successful_payment`) and Platega webhooks.
  - Promo codes (`/promo`, `menu_promo`) and referral rewards (`menu_referral`).
- **Keys & Devices (`_keys/`)**:
  - **Happ / `deytt./connect`**: issues/manages `sub_token` links (`/sub/token/{token}`) and shows active Happ and `./connect` device slots separately (`happ_devices` vs `deytt_app_devices`), allowing per-device disconnect/revoke/restore.
  - **AmneziaWG 1.5 & 3.1**: creates per-server peers across configured `AWG15_SERVERS_JSON` and `AWG31_SERVERS_JSON` contours and directs users to `/amnezia/token/{token}` or `.conf` / `vpn://` delivery.
  - **MTProxy**: displays `tg://` links, quota/traffic summary (`menu_traffic`), and self-grant (`keys_proxy_grant`) via `vpn-admin` internal API.
  - **Key Reset & Online Check**: scoped reset (`keys_reset_hysteria`, `keys_reset_awg`, `keys_reset_awg31`, or full `keys_reset`) and live connection status.
- **Support (`_support/`, `_menu/tickets.py`)**: Ticket creation with category/protocol/OS survey (`SurveyStates`) forwarded to `SUPPORT_GROUP_ID`, live two-way operator reply relay, and `/ticket_close`.
- **Operations & Admin (`admin.py`, `telegram_operations.py`)**: Inline block/unblock callbacks, `/broadcast_update`, and `/ops` controls in the ops chat.

## FSM States (`states.py`)

| Group | States |
|---|---|
| `MenuStates` | `main_menu`, `my_keys`, `help_menu`, `instructions` |
| `KeyStates` | `generating`, `showing_keys`, `resetting`, `who_connected` |
| `SupportStates` | `confirm_ticket`, `waiting_for_ticket_details`, `survey`, `waiting_for_text`, `waiting_for_support_description`, `ticket_open` |
| `LanguageStates` | `choosing_language` |
| `InstructionStates` | `choosing_protocol`, `choosing_device`, `choosing_distro`, `showing_instruction` |
| `PromoStates` | `waiting_for_code` |
| `SubscriptionStates` | `choosing_devices` |

## Key Environment Variables (`uebot/.env.example`)

- **Telegram & Ops**: `BOT_TOKEN`, `ADMIN_TG_ID`, `SUPPORT_GROUP_ID`, `REQUIRED_CHANNEL_ID`, `REQUIRED_CHANNEL_URL`.
- **PostgreSQL**: `PG_USER`, `PG_PASS`, `PG_HOST`, `PG_PORT`, `PG_DB`, `DB_POOL_MIN_SIZE`, `DB_POOL_MAX_SIZE`.
- **Endpoints & Internal Bridge**: `SERVER_URL`, `HAPP_SUBSCRIPTION_HOST`, `VPN_ADMIN_INTERNAL_URL` (`http://127.0.0.1:8000`), `MINIAPP_INTERNAL_TOKEN`, `PLATEGA_CALLBACK_HOST`, `PLATEGA_CALLBACK_PORT`.
- **Protocols**: `AWG_PATH`, `AWG31_BETA_ENABLED`, `AWG31_PORT`, `AWG31_SERVER_CONFIG`, `AWG15_SERVERS_JSON`, `AWG31_SERVERS_JSON`, `AWG_SERVER_LABELS_JSON`, `HYSTERIA_CERT`, `OPENSSL_PATH`.
- **Payments & Billing**: `PLATEGA_*`, `TRIAL_DAYS`, `PRICE_*_MONTH_STARS` (overridden by shared catalog/DB).
