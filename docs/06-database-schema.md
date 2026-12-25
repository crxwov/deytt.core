# Database Schema (PostgreSQL)

**Database:** `vpn_db` (`127.0.0.1:5432` default) | **Driver:** `asyncpg`

Both `vpn-admin` (`app/_database/migrations/*.py`) and `uebot` (`_database/core.py`) share `vpn_db` and run idempotent startup migrations (`IF NOT EXISTS` / `ADD COLUMN IF NOT EXISTS`). `vpn-admin` wraps `asyncpg` with `?` → `$1, $2` placeholder conversion (`app/_database/compat.py`).

## Admin, Auth & Security (`admin_security.py`, `base.py`)

| Table | Purpose | Key Columns |
|---|---|---|
| `users` | Admin panel accounts | `id`, `username` (UNIQUE), `password` (bcrypt), `is_admin`, `admin_role` (`owner`/`admin`/`support`/`network_operator`/`observer`), `mfa_secret_enc` (Fernet), `mfa_enabled`, `mfa_last_counter`, `recovery_codes`, `is_active` |
| `sessions` | Admin web sessions (30m idle TTL) | `token` (PK), `data` (JSON), `last_seen_at` |
| `login_rate_limits` | Admin login brute-force tracker (5 / 900s) | `ip_address` (PK), `failed_count`, `window_started_at`, `blocked_until` |
| `admin_audit_events` | Append-only metadata audit log (no secrets/bodies) | `id`, `event_type`, `actor_user_id`, `actor_role`, `method`, `route`, `status_code`, `client_ip`, `created_at` |
| `admin_jobs` | Background provisioning / restart / DNS jobs | `id`, `job_type`, `server_id`, `status`, `step`, `progress`, `messages`, `error`, `result`, `updated_at` (abandoned >15m) |
| `admin_trusted_devices` | Remembered trusted admin devices | `id`, `user_id`, `token_hash`, `created_at`, `last_seen_at`, `is_active` |
| `runtime_settings` | Mutable operational settings (e.g. probe intervals) | `key` (PK), `value`, `updated_at` |

## Customer Accounts, Sessions & Devices (`base.py`, `profiles.py`, `happ_devices.py`, `mobile_pair.py`)

| Table | Purpose | Key Columns |
|---|---|---|
| `tg_users` | Customer accounts (Telegram, Web, Google, Email) | `tg_id` (PK), `username`, `first_name`, `email`, `invite_code`, `access_type` (`trial`/`premium`/`none`), `lang`, `ui_theme`, `role`, `auth_hash` (historical), `sub_token` (32B urlsafe), `blocked_at`, `subscription_expires_at`, `subscription_device_limit`, `subscription_tariff_code`, `subscription_unlimited_devices`, `trial_used_at`, `promo_discount_percent`, `promo_discount_expires_at`, `last_bot_message_id`, `anchor_message_id`, `onboarding_completed_at` |
| `tg_app_sessions` | Web cabinet, Mini App & `./connect` bearer sessions | `token_hash` (PK), `tg_id`, `label`, `auth_method`, `created_at`, `expires_at` |
| `tg_mobile_pair_challenges` | One-time mobile pairing challenges | `challenge_id` (PK), `code`, `tg_id`, `status`, `expires_at`, `created_at` |
| `email_verification_codes` | Email OTP verification & linking codes | `id`, `email`, `code`, `tg_id`, `purpose`, `created_at`, `expires_at`, `attempts`, `used_at` |
| `channel_membership_checks` | Cached required-channel verification | `tg_id` (PK), `is_member`, `checked_at` |
| `happ_devices` | Happ client HWID device slots & blocks | `id`, `tg_id`, `hwid`, `device_os`, `os_version`, `device_model`, `user_agent`, `first_seen`, `last_seen`, `blocked_at`, UNIQUE `(tg_id, hwid)` |
| `deytt_app_devices` | `deytt./connect` per-category slots (1 `mobile` + 1 `desktop`) | `(tg_id, device_class)` PK (`mobile`/`desktop`), `hwid`, `session_token_hash`, `device_model`, `blocked_at`, `created_at` |
| `deytt_app_known_devices` | Historical known `./connect` installations | `tg_id`, `hwid`, `device_class`, `platform`, `device_model`, `last_seen` |

## VPN Clients, Telemetry & Infrastructure (`base.py`, `profiles.py`, `telemetry.py`, `servers.py`, `probe_history.py`)

| Table | Purpose | Key Columns |
|---|---|---|
| `clients` | AWG (`wireguard`/`wireguard31`/`amnezia_isolated`) & Hysteria/multi keys | `id`, `name` (UNIQUE), `type`, `config`, `client_pubkey`, `ip_address` (partial unique active AWG IP index), `created_at`, `first_seen`, `is_active`, `tg_id` |
| `obfuscation_profiles` | Seeded Hysteria 2 (4) and AWG 1.5 (`default`) profiles | `id`, `protocol`, `name` (UNIQUE), `display_name`, `description`, `config_json`, `port`, `is_active` |
| `client_traffic_counters` | Latest RX/TX snapshots, monthly LTE/AWG sums & deltas | `client_id`, `source_id`, `last_rx_delta`, `last_tx_delta`, `month_period`, `rx_month_bytes`, `tx_month_bytes` |
| `client_ip_history` | Observed client source IPs | `client_id`, `ip_address`, `first_seen`, `last_seen` |
| `traffic_usage_buckets` | Aggregated traffic deltas (7d min / 90d hr / 24m day) | `client_id`, `tg_id`, `source_id`, `granularity`, `bucket_start`, `rx_bytes`, `tx_bytes` |
| `app_client_events` | Sanitized `./connect` error codes (30d retention) | `(tg_id, event_id)` PK, `schema_version`, `platform`, `app_version`, `error_code`, `created_at` |
| `servers` | Edge & MTProxy node inventory | `id`, `name`, `domain`, `ssh_host`, `ssh_user`, `ssh_port`, `ssh_fingerprint`, `provisioning_status`, `mtproxy_enabled`, `mtproxy_endpoint`, `mtproxy_port`, `mtproxy_tls_domain`, `mtproxy_transport`, `mtproxy_config_hash` |
| `external_probe_history` | External reachability check results | `id`, `target_id`, `status`, `latency_ms`, `detail`, `checked_at` |

## Billing, Tariffs, Promos & Referrals (`base.py`, `payment_ledger.py`, `tariff_prices.py`)

| Table | Purpose | Key Columns |
|---|---|---|
| `tariff_price_catalog` | Singleton owner-editable price grid (`schema_version=2`) | `singleton` (PK), `prices` (JSONB), `revision`, `schema_version`, `previous_prices`, `previous_revision`, `updated_at` |
| `checkout_quotes` | Immutable pre-checkout snapshots (`stars` / `platega`) | `quote_id` (PK), `tg_id`, `provider`, `purchase_code`, `purchase_snapshot` (JSONB), `created_at` |
| `payments` | Idempotent confirmed payment ledger | `id`, `tg_id`, `telegram_charge_id` (UNIQUE), `tariff_code`, `stars_amount`, `paid_amount`, `currency`, `checkout_quote_id`, `entitlement_status` (`unknown`/`recorded`/`needs_review`), `entitlement_issue`, `reversed_at`, `reversal_cleanup_pending`, `created_at` |
| `promo_codes` | Discount, trial-discount, and reward promo codes | `id`, `code` (UNIQUE), `reward_type`, `reward_value`, `reward_tariff_code`, `max_uses`, `used_count`, `discount_percent`, `expires_at`, `is_active` |
| `promo_code_redemptions` | Per-user promo redemption lock | `id`, `promo_code_id`, `tg_id`, UNIQUE `(promo_code_id, tg_id)` |
| `promo_campaign_migrations` | Idempotent one-shot promo seed guard | `campaign_key` (PK), `applied_at` |
| `referrals` | Inviter/invitee referral links & reward status | `invitee_tg_id` (PK), `inviter_tg_id`, `rewarded_at`, `reward_days` |
| `user_claim_history` | Persistent trial & referral claim history | `tg_id` (PK), `trial_claimed_at`, `referral_rewarded_at` |

## MTProxy & AWG Quotas (`mtproxy.py`, `plans.py`, `awg.py`)

| Table | Purpose | Key Columns |
|---|---|---|
| `tg_proxies` | Personal `mtprotoproxy` secrets & snapshots | `id`, `tg_id`, `name` (UNIQUE), `server_id`, `endpoint`, `port`, `secret_hex` (UNIQUE), `tls_domain`, `mode` (`tls`/`secure`/`classic`), `max_conns`, `quota_bytes`, `expires_at`, `status` (`active`/`revoked`), `plan_id`, `curr_connects`, `last_seen_at` |
| `tg_proxy_counters` | Cumulative proxy octets/connects across epochs | `proxy_id` (PK), `counter_epoch`, `checkpoint_octets`, `checkpoint_connects`, `total_octets`, `total_connects` |
| `proxy_plans` | Multi-node shared MTProxy quota plans | `id`, `tg_id`, `quota_bytes`, `per_key_conns`, `used_bytes`, `expires_at`, `status`, `self_grant_claimed_at`, `trial_unlimited_until`, `quota_exempt_bytes` |
| `awg_plans` | Account-wide monthly AWG quota plans | `id`, `tg_id`, `quota_bytes`, `used_bytes`, `last_sum`, `expires_at`, `status`, `note` |
| `proxy_issue_requests` / `awg_issue_requests` | Queued async grant requests reconciled by bot | `id`, `tg_id`, `status`, `created_at` |

## Support, Logs, Localization & Marketing (`base.py`, `support_messages.py`)

| Table | Purpose | Key Columns |
|---|---|---|
| `tickets` | Support tickets & survey JSONB | `id`, `tg_id`, `status` (`open`/`closed`), `message_text`, `survey_data`, `created_at`, `closed_at`, `admin_reply_message_id` |
| `support_ticket_messages` | Two-way ticket message history & delivery status | `id`, `ticket_id`, `sender_role`, `body`, `delivery_status`, `created_at` |
| `user_actions` | Bot & cabinet user audit trail | `id`, `tg_id`, `action_type`, `payload`, `timestamp` |
| `translations` | Dynamic DB translation overrides | `id`, `lang`, `key`, `value`, UNIQUE `(lang, key)` |
| `marketing_campaigns` / `marketing_assets` / `marketing_clicks` | Tracked marketing assets & click attribution | `slug`, `destination_url`, `stored_name`, `media_type`, `event_type`, `clicked_at` |
