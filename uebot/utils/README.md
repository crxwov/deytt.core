# `uebot/utils/`

Shared helper modules for `uebot`.

## Modules

- `message_manager/` (`__init__.py`, `banner.py`, `sending.py`, `tracking.py`) — Single-window UX manager (`MessageManager`) tracking `last_bot_message_id` in PostgreSQL so edits, banner switches, and config document sends replace previous windows cleanly.
- `crypto.py` — Cryptographic token/hash utilities using `secrets` and constant-time comparison.
- `validators.py` — Input validation and sanitization helpers.
- `admin_client.py` — Loopback HTTP client for calling `vpn-admin` `/admin/api/internal/*` endpoints with `X-Internal-Token`.
- `key_operations.py` — Shared key generation, AWG peer management, and reset helpers used by bot callbacks and `/internal/miniapp/keys/*`.
- `traffic_format.py` — Human-readable byte/traffic formatting helpers.
