# Web Admin Panel & Backend (`vpn-admin`)

**Path:** `vpn-admin/` | **Unit:** `vpn-admin.service` | **Entrypoint:** `python main.py` (default `127.0.0.1:8000`)  
**Stack:** FastAPI, Uvicorn, asyncpg (PostgreSQL), Jinja2, bcrypt, pydantic-settings, pyotp, cryptography (Fernet)

## Security Architecture

1. **Nginx** (external edge): Terminates TLS and proxies `/admin/` to `127.0.0.1:8000`, while serving `public-site/` separately (`server-configs/nginx/nl-site.conf`).
2. **FastAPI** (`main.py`, `app/security.py`, `app/admin_mfa.py`):
   - `AdminPathPrefixMiddleware`: Keeps relative admin redirects under `/admin/` while leaving `/sub/`, `/amnezia/`, `/api/hysteria-auth`, `/health`, and `/static/` untouched.
   - `SecurityHeadersMiddleware`: Sets `X-Content-Type-Options: nosniff`, `Strict-Transport-Security` (HTTPS), masks `Server: nginx`, sets `Cache-Control: no-store` on `/admin/*` and HTML responses, sets CSP/frame headers for browser routes, and excludes machine-readable VPN client paths (`/sub/`, `/amnezia/`, `/api/hysteria-auth`, `/api/external-probe/`) from browser-only CSP/frame headers.
   - `LoginRateLimiter`: PostgreSQL-backed sliding window (**5 attempts per 900s**, 15-minute block), trusting `X-Forwarded-For`/`X-Real-IP` only from loopback proxies.
   - **Admin Sessions**: `session_token` cookie (`HttpOnly`, `Secure`, `SameSite=Strict`), **30-minute idle timeout** (`ADMIN_SESSION_IDLE_SECONDS`), re-validated against PostgreSQL on every request.
   - **Mandatory TOTP MFA**: Encrypted at rest with Fernet (`ADMIN_MFA_ENCRYPTION_KEY`) plus one-time hashed recovery codes. Losing `ADMIN_MFA_ENCRYPTION_KEY` without re-encrypting secrets locks out all admins.
   - **RBAC & Step-Up Auth**: Roles `owner`, `admin`, `support`, `network_operator`, `observer` enforced via route allowlists (`role_allows_path`). Sensitive reads/mutations (keys, configs, exports, payments, telemetry, tariffs, notifications, support, staff MFA changes, server DNS/restarts) require recent password + MFA step-up (`/admin/security/step-up`).
   - **CSRF & Audit**: `X-CSRF-Token` required on all mutating `/admin/api/*` requests; logout is `POST` only; mutating and sensitive-read admin actions write metadata-only rows to append-only `admin_audit_events`.
   - **Disabled OpenAPI**: `docs_url=None`, `redoc_url=None`, `openapi_url=None`.
   - **Internal API**: `/admin/api/internal/*` is guarded by constant-time `X-Internal-Token` (`MINIAPP_INTERNAL_TOKEN`).

## Code Layout

- `main.py`: Initializes `db.init()`, `usage_tracker`, `mtproxy` monitor, and `openflux`, mounts `/admin/static`, exposes `GET /health`, and registers `app.routers` + `speed_measurement_router`.
- `app/config.py`: Pydantic `Settings` with strict validation for `ADMIN_PASSWORD`, `HYSTERIA_PASSWORD`, PostgreSQL DSN completeness, `HYSTERIA_PRIMARY_PORT_OVERRIDE`, and Reality keys/short IDs.
- `app/database.py` & `app/_database/`: `asyncpg` pool (`PG_POOL_MIN_SIZE`/`PG_POOL_MAX_SIZE`), SQLite-style `?` → `$1` compatibility helpers, repositories, and modular migrations under `app/_database/migrations/`.
- `app/protocols.py` & `app/_protocols/`: `ProtocolManager` for AmneziaWG (`1.5`/`3.1`), Hysteria 2, Xray (`VLESS`, `Trojan`, cascades), Happ routing headers, and sing-box JSON generation.
- `app/mtproxy/`: `alexbers/mtprotoproxy` config builder, SSH (`deytt-mtproxy`) and local (`sudo -n`) runners, plan issuance/revocation, epoch counters, and background monitor.
- `app/personal_anytls.py`, `app/personal_l3ap.py`, `app/personal_lte.py`, `app/openflux.py`: Personal AnyTLS injection, direct `l3ap/2` route injection (`deytt.l3ap_routes` for `./connect`), personal LTE/CDN profile injection, and OpenFlux pilot endpoint.
- `app/direct_domains.py`: Authoritative Russian direct-bypass domain list (~75 minimized ancestors plus `\.ru$` / `\.xn--p1ai$`; Telegram/Discord remain proxied).
- `app/scripts/`: `sync_xray_clients.py`, `xray_config_guard.py`, `check_auto_pick_edges.py`, `register_edge_node.py`, `fleet_watchdog.py`, `verify_happ_subscription.py`.

## HTTP Endpoints

### Admin Auth & Security (`clients/auth.py`, `admin_security.py`)
- `GET /admin/`, `POST /admin/login`, `POST /admin/logout`
- `GET, POST /admin/security/mfa`, `GET, POST /admin/security/step-up`, `GET /admin/security`
- `POST /admin/security/devices/{device_id}/revoke`, `POST /admin/api/security/sessions/{session_id}/revoke`, `POST /admin/api/security/sessions/revoke-others`
- `GET, POST /admin/api/security/staff`, `PATCH /admin/api/security/staff/{user_id}`, `POST /admin/api/security/staff/{user_id}/reset-mfa`

### Clients, Users & Profiles (`clients/`, `user_detail.py`, `user_security.py`, `profiles.py`)
- `GET /admin/clients`, `POST /admin/client/add`, `POST /admin/client/delete/{client_id}`, `GET /admin/client/{client_id}/config`, `GET /admin/client/{client_id}/vpn-key`, `GET /admin/clients/export.csv`, `GET /admin/api/clients/stats`, `GET /admin/api/clients/{client_id}/ip-history`, `POST /admin/api/clients/mass-delete`
- `GET /admin/users`, `GET /admin/tg-users` (redirect), `GET /admin/tg-users/{tg_id}`, `GET /admin/users/export.csv`
- `POST /admin/api/users/{tg_id}/role|attach-client|ban|unblock|reset-keys`, `POST /admin/api/tg-users/{tg_id}/forget`
- `POST /admin/api/tg-users/{tg_id}/happ-devices/{device_id}/revoke|restore`
- `GET /admin/profiles`, `GET|POST /admin/api/profiles`, `PUT|DELETE /admin/api/profiles/{profile_id}`
- `GET /admin/promos`, `POST /admin/api/promos`, `PATCH|DELETE /admin/api/promos/{promo_id}`, `POST /admin/api/promos/{promo_id}/toggle`

### Operations, Servers, Telemetry & Availability (`operations/`)
- `GET /admin/dashboard`, `GET /admin/api/dashboard/stats`, `GET /admin/api/system/stats`
- `GET /admin/renewals`, `GET /admin/renewals/export.csv`
- `GET /admin/logs`, `GET /admin/logs/export.csv`
- `GET /admin/ops`, `GET /admin/api/ops/health`, `GET /admin/api/ops/external-probe`, `POST /admin/api/ops/xray-sync`
- `GET /admin/availability`, `GET|POST /admin/api/ops/external-probe/settings`
- `GET /admin/servers`, `GET /admin/api/servers/{id}/services`, `POST /admin/api/servers/{id}/services/{service_id}/restart`, `GET /admin/api/servers/{id}/operations/{job_id}`, `GET|POST /admin/api/servers/{id}/dns`, `GET /admin/api/servers/{id}/dns/jobs/{job_id}`, `POST /admin/api/servers/fingerprint`, `POST /admin/api/servers/provision`, `GET /admin/api/servers/jobs/{job_id}`
- `GET /admin/telemetry`, `GET /admin/api/telemetry/traffic|apps|releases`
  - Telemetry stores raw source RX/TX deltas (7d minute, 90d hourly, 24m daily buckets) and `app_client_events` (30d retention, UUID-deduplicated).

### Payments, Tariffs, Support, Notifications, Marketing & MTProxy
- `GET /admin/payments`, `GET /admin/api/payments` (read-only ledger)
- `GET /admin/tariffs`, `GET|POST /admin/api/tariffs`
- `GET /admin/support`, `GET /admin/api/support/tickets`, `GET /admin/api/support/tickets/{id}`, `POST /admin/api/support/tickets/{id}/reply|close`, `POST /admin/api/support/messages/{id}/delivery`
- `GET /admin/notifications`, `POST /admin/api/notifications/preview|send`, `GET /admin/api/notifications/jobs/{job_id}`
- `GET /admin/marketing`, `POST /admin/api/marketing/campaigns`, `POST /admin/api/marketing/campaigns/{id}/images|generate` (+ public `/marketing/media/*`, `/go/*`)
- `GET /admin/tg-proxies`, `POST /admin/api/tg-proxies`, `POST /admin/api/tg-proxies/{id}/revoke|restore`, `PUT|DELETE /admin/api/tg-proxies/{id}`, `POST /admin/api/tg-proxies/sync|stats-refresh|nodes`, `POST /admin/api/tg-proxies/nodes/{id}/bootstrap`
- Internal loopback (`X-Internal-Token`): `POST /admin/api/internal/proxy-plans`, `GET /admin/api/internal/proxy-plans/status`, `POST /admin/api/internal/awg-plans`, `POST /admin/api/internal/user-plans/revoke`, `GET /admin/api/internal/traffic-summary`

### Public & Client Endpoints
- **Health & Auth**: `GET /health`, `POST /api/hysteria-auth`
- **External Probe**: `GET /api/external-probe/config|status`, `POST /api/external-probe/report`
- **Subscriptions (`subscriptions.py`)**:
  - `GET /sub/token/{token}` (`?format=singbox|hysteria|text|amneziawg|amneziawg31|openflux`; browser without `format` renders `happ_install.html`)
  - `GET /sub/token/{token}/add` (Happ deep-link launcher)
  - `GET /amnezia/token/{token}`, `/amnezia/token/{token}/open`, `/amnezia/token/{token}/config`
- **Telegram Mini App, Web Cabinet & `deytt./connect` API (`/api/tg/*`)**:
  - Auth & linking: `/api/tg/turnstile/status|verify`, `/api/tg/auth`, `/api/tg/widget-auth`, `/api/tg/web-auth`, `/api/tg/email/send-code|verify-code|unlink`, `/api/tg/logout`
  - Mobile pairing: `/api/tg/mobile/pair/cabinet|start|check|verify`
  - Account & devices: `/api/tg/me`, `/api/tg/me/avatar`, `/api/tg/keys`, `/api/tg/keys/generate|reset`, `/api/tg/happ/devices/revoke|restore`, `/api/tg/sessions`, `/api/tg/sessions/revoke`, `/api/tg/settings`, `/api/tg/traffic`, `/api/tg/proxy/grant`
  - Commerce & promo: `/api/tg/tariffs`, `/api/tg/quote`, `/api/tg/checkout`, `/api/tg/payment-status`, `/api/tg/promo/check`, `/api/tg/promo`, `/api/tg/referral`
  - Support & diagnostics: `/api/tg/support/tickets`, `GET|POST /api/tg/support`, `/api/tg/support/messages`, `/api/tg/support/close`, `POST /api/tg/app-events`, `GET /api/tg/mobile/probe/download`

## Redesign Target

Planned admin UI redesign specifications remain in [admin-redesign.md](admin-redesign.md) and [admin-redesign-mockups.html](admin-redesign-mockups.html). Deployed behavior changes only as implementation PRs are merged.
