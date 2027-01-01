# deytt./core Module Architecture

## High-Level Topology

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                             PostgreSQL (vpn_db)                         │
│  tg_users, clients, obfuscation_profiles, payments, checkout_quotes,    │
│  tariff_price_catalog, promo_codes, happ_devices, deytt_app_devices,    │
│  servers, tg_proxies, proxy_plans, awg_plans, traffic_usage_buckets,    │
│  app_client_events, external_probe_history, tickets, admin_audit_events │
└───────────────┬───────────────────────────────┬─────────────────────────┘
                │                               │
       ┌────────▼────────┐             ┌────────▼────────┐
       │      uebot      │◄─loopback──►│    vpn-admin    │
       │   (aiogram 3 +  │  (:8091 /   │    (FastAPI +   │
       │  aiohttp :8091) │   :8000)    │  Uvicorn :8000) │
       └────────┬────────┘             └────────┬────────┘
                │                               │
       ┌────────▼───────────────────────────────▼────────────────────────┐
       │                      Data & Edge Plane                           │
       │  AmneziaWG (awg0/awg3 via sync_awg.py & SSH)                     │
       │  Hysteria 2 (multi-region UDP, TrafficStats, /api/hysteria-auth) │
       │  Xray (VLESS Reality/XHTTP/WS, Trojan, RU cascade, hot sync)     │
       │  AnyTLS, l3ap/2, OpenFlux pilot, MTProxy (alexbers/mtprotoproxy) │
       └──────────────────────────────────────────────────────────────────┘
```

**Core Stack:**
- **Telegram Bot (`uebot/`)**: Python 3, aiogram 3 (`MemoryStorage`), asyncpg, aiohttp callback/bridge server.
- **Admin & Subscription Backend (`vpn-admin/`)**: Python 3, FastAPI, Uvicorn, asyncpg, Jinja2, bcrypt, pydantic-settings, pyotp, cryptography (Fernet).
- **Public Website & Mini App (`public-site/`)**: React 18, Vite 5, Tailwind CSS 3, Radix UI, Framer Motion.
- **Database**: Shared PostgreSQL (`vpn_db`) with idempotent startup migrations in both `uebot` and `vpn-admin`.
- **Reverse Proxy**: Nginx (`server-configs/nginx/`).
- **Firewall & Host OS**: nftables (`server-configs/firewall/deytt-filter.nft`) / UFW on edge nodes; Arch Linux (core) and Ubuntu/Debian (edge nodes).

---

## `shared` — Cross-Service Python Modules

**Path:** `shared/`

Shared helpers imported by both `uebot` and `vpn-admin` (and root utilities) to avoid duplicated logic:

```text
shared/
├── tariff_catalog.py       # Canonical preset & 1..30 custom tariff grid (first-month & renewal pricing)
├── awg_config.py           # Canonical AWG 1.5 / 3.1 parameters & config builders
└── async_tasks.py          # Shared asyncio task lifecycle helpers
```

---

## `uebot` — Telegram Bot

**Path:** `uebot/` | **Entrypoint:** `python bot.py` | **Details:** [01-telegram-bot.md](01-telegram-bot.md)

```text
uebot/
├── bot.py                  # Dispatcher, middlewares, background loops, aiohttp :8091 server
├── config.py               # Environment config, AWG catalogs, tariff catalog import
├── database.py             # Facade composing _database/* mixins
├── awg_config.py           # Thin re-export of shared/awg_config.py
├── tariff_catalog.py       # Thin re-export of shared/tariff_catalog.py
├── states.py               # FSM states (Menu, Key, Support, Language, Instruction, Promo, Subscription)
├── _database/              # core, users, clients, support, subscriptions, promos, referrals, notifications
├── handlers/               # Facades (auth, keys, menu, subscription, support, admin, poll, telegram_operations)
│   └── _{auth,keys,menu,subscription,support}/  # Domain handler modules
├── keyboards/              # Modular inline keyboard builders
├── locales/                # i18n catalogs (ru, en, uk, kk) & completeness checks
├── middlewares/            # channel_subscription, error_handler, logging, rate_limit (60 req/min)
├── payments/               # platega, miniapp_checkout, miniapp_keys
├── services/               # email_service, notifications, update_broadcaster
├── scripts/                # reconcile_standard_awg.py
└── utils/                  # crypto, validators, admin_client, key_operations, traffic_format, message_manager/
```

---

## `vpn-admin` — Admin Panel & Subscription Backend

**Path:** `vpn-admin/` | **Entrypoint:** `python main.py` | **Details:** [02-vpn-admin.md](02-vpn-admin.md)

```text
vpn-admin/
├── main.py                 # FastAPI app, lifespan (db.init, usage_tracker, mtproxy monitor, openflux)
├── app/
│   ├── config.py           # Pydantic Settings (validated secrets, protocol/edge/probe/MTProxy settings)
│   ├── database.py         # Facade over _database/*
│   ├── _database/          # connection, compat, repositories, shared, migrations/*
│   ├── protocols.py        # ProtocolManager facade
│   ├── _protocols/         # connections/ (Hysteria2, VLESS, Trojan, Happ, multi), subscriptions/ (singbox, awg, routing)
│   ├── mtproxy/            # MTProxy config builder, SSH/local runners, servers, plans, metrics, monitor, deploy
│   ├── openflux.py         # Managed OpenFlux pilot integration
│   ├── personal_anytls.py  # Dedicated direct AnyTLS profile injection
│   ├── personal_l3ap.py    # Direct l3ap/2 routes injected into deytt.l3ap_routes for ./connect
│   ├── personal_lte.py     # Personal LTE/CDN Xray & Hysteria endpoint injection
│   ├── direct_domains.py   # Canonical Russian direct-bypass domain list
│   ├── tariff_catalog.py   # Thin re-export of shared/tariff_catalog.py
│   ├── tariff_prices.py    # DB-backed tariff_price_catalog loader/editor
│   ├── security.py         # SecurityHeaders, AdminPathPrefix, AdminSession, LoginRateLimiter, CSRF, step-up
│   ├── admin_mfa.py        # TOTP MFA & Fernet-encrypted secrets + recovery codes
│   ├── routers/
│   │   ├── clients/        # auth, listing, mutations, configs, stats, users
│   │   ├── operations/     # availability, dashboard, export, health, logs, ops, servers, telemetry
│   │   ├── tg/             # auth, catalog, keys, me, mobile_diagnostics, mobile_pair, promo, proxy, session, settings, support, traffic
│   │   ├── tg_proxies/     # page, crud, nodes, internal API
│   │   └── *.py            # subscriptions, profiles, marketing, user_detail, user_security, external_probe, admin_security, support_admin, payments_admin, tariffs_admin, notifications_admin, hysteria_auth, system, telegram_operations
│   └── scripts/            # sync_xray_clients.py, xray_config_guard.py, check_auto_pick_edges.py, register_edge_node.py, fleet_watchdog.py, verify_happ_subscription.py
├── templates/              # Jinja2 templates for /admin/*
├── static/                 # Admin CSS/JS
└── tests/                  # pytest suite
```

---

## `public-site` — Website & Telegram Mini App

**Path:** `public-site/` | **Details:** [../public-site/README.md](../public-site/README.md), [telegram-cabinet.md](telegram-cabinet.md)

- Built with React 18, Vite 5, Tailwind CSS 3, and Radix UI (`npm run build` → `dist/`).
- Serves `deytt.space` (`index.html`, routing for `/`, `/connect/`, `/network/`, `/tariffs/`, `/info/`) and the Telegram Mini App (`/tg/index.html`) directly via Nginx (`server-configs/nginx/nl-site.conf`).
- Includes `public-site/scripts/sync_connect_releases.py` and `prune_connect_releases.py` for syncing and pruning `deytt./connect` installers under `/var/www/deytt-nl/connect/releases/` (with detached Ed25519 `windows_msi_signature` verification).

---

## `edge-node`, `server-configs`, `tools` & `sync_awg.py`

- **`edge-node/`**: Portable Docker Compose (and native fallback) stack deploying Nginx + Xray + Hysteria 2 + certbot + `openflux-manager`, provisioned via `edge-node/scripts/provision-and-register.sh`, plus `edge-node/l3ap/install-l3ap.sh` for idempotent `l3ap-server` deployment. See [08-edge-node-deployment.md](08-edge-node-deployment.md).
- **`server-configs/`**: Canonical Nginx (`nl-site.conf`, `ru-multi-xhttp.conf`, `ru-regional-ingress.conf`, `stream-auto-pick.conf`, etc.), systemd units (`vpn-admin.service`, `uebot.service`, `hysteria-server@.service`, `deytt-anytls.service`, `deytt-connect-retention.*`, etc.), nftables, sysctl, MTProxy wrappers, and speedtest agent.
- **`tools/`**:
  - `external_probe/`: Outbound-only reachability probe (`deytt_external_probe.py`), `awg_probe_helper.py`, `vpn_alerts.py`, `gtk_dashboard.py`, `tty_dashboard.py`.
  - `check_awg_catalog.py`: Preflight validator for `AWG15_SERVERS_JSON` / `AWG31_SERVERS_JSON`.
  - `direct_google_ipv6.py` & `selective_google_egress.py`: Same-node Google IPv6 egress preparation and legacy DE-hop helper.
  - `deploy-*.sh` & `qa-*.cjs`: Scoped deployment and Playwright QA scripts for cabinet and public site.
- **`sync_awg.py`**: Atomic PostgreSQL → AmneziaWG peer synchronizer for `awg0.conf` (`10.8.0.x`, 51820) and `awg3.conf` (`10.8.3.x`, 51823) with file locking, key/IP validation, backups, and rollback. See [03-amneziawg.md](03-amneziawg.md).
