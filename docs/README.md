# deytt./core Documentation

Service infrastructure built on PostgreSQL, FastAPI, aiogram 3, aiohttp, React 18 / Vite, Nginx, AmneziaWG, Hysteria 2, Xray, AnyTLS, TUIC, l3ap/2, and MTProxy.

## Core Modules & Operations

| Area | Summary | Doc |
|---|---|---|
| Architecture | Repository layout and cross-module data flow | [MODULES.md](MODULES.md) |
| Telegram bot | `uebot` handlers, FSM, billing, key issuance, single-window UX | [01-telegram-bot.md](01-telegram-bot.md) |
| Admin & API | `vpn-admin` FastAPI panel, RBAC/MFA, subscriptions, Mini App API | [02-vpn-admin.md](02-vpn-admin.md) |
| Public site | `deytt.space` SPA and `/tg/` Mini App (`public-site/`) | [../public-site/README.md](../public-site/README.md) |
| Database | PostgreSQL tables, migrations, counters, and ledgers | [06-database-schema.md](06-database-schema.md) |
| Security | Host hardening, MFA/step-up, CSRF, guarded Xray rollout | [07-security-hardening.md](07-security-hardening.md) |

## Protocols, Subscriptions & Edge Fleet

| Area | Summary | Doc |
|---|---|---|
| AmneziaWG | AWG 1.5 (`awg0`) / 3.1 (`awg3`), `sync_awg.py`, quotas | [03-amneziawg.md](03-amneziawg.md) |
| Hysteria 2 | Multi-region QUIC endpoints, port hopping, TrafficStats, auth | [04-hysteria2.md](04-hysteria2.md) |
| Xray, AnyTLS & l3ap/2 | VLESS Reality/XHTTP/WS, Trojan, RU cascades, LTE, AnyTLS, direct l3ap/2, hot sync | [05-xray.md](05-xray.md) |
| Edge nodes | Portable Docker/native edge provisioning and Google IPv6 egress | [08-edge-node-deployment.md](08-edge-node-deployment.md) |
| Edge installer | `edge-node/` Compose stack and `provision-and-register.sh` | [../edge-node/README.md](../edge-node/README.md) |
| MTProxy | Per-user `mtprotoproxy` keys, plans, quotas, restricted SSH/local runners | [09-telegram-mtproxy.md](09-telegram-mtproxy.md) |
| Tariffs | 6 presets + 1..30 custom device grid, Stars/RUB, catalog v2 | [subscription-tariffs.md](subscription-tariffs.md) |
| Native clients | `deytt./connect` mobile/desktop slots, sessions, Happ HWID bounds | [../vpn-admin/docs-mobile-account.md](../vpn-admin/docs-mobile-account.md) |
| Web cabinet | Telegram Mini App `/tg/` design, shaders, QA, and deployment | [telegram-cabinet.md](telegram-cabinet.md) |
| OpenFlux | Managed OpenFlux Cups pilot subscription & exit worker | [openflux-managed-pilot.md](openflux-managed-pilot.md) |
| Brand | Brand copy rules | [brand-style.md](brand-style.md) |

## Architecture

```text
                       ┌──► PostgreSQL ◄── sync_awg.py ──► AmneziaWG (awg0 / awg3)
Telegram Bot (uebot) ──┤
  ▲  ▲  loopback       │
  │  │  (:8091)        ├──► vpn-admin (:8000) ──► Subscriptions (/sub/token/*, /amnezia/token/*)
Nginx ─────────────────┤                          ├─► Happ / Connect / Mini App API (/api/tg/*)
  │                    │                          ├─► Xray hot sync & edge fleet (VLESS, Trojan, AnyTLS)
  └──► public-site     │                          └─► MTProxy nodes (alexbers/mtprotoproxy)
       (deytt.space)   └──► External Probe ──────────► /api/external-probe/* & vpn_alerts
```

## Quick Setup (Local / Server)
- **Repository**: Clone this repository and configure each component via `.env`.
- **Runtime paths**: Production runtime paths and users are configured in `.env` and systemd units.
- **Python environments**: `uebot/` and `vpn-admin/` use Python 3.10+ virtualenvs with `requirements.txt` and `.env` copied from `.env.example`.
- **Frontend build**: `cd public-site && npm install && npm run build` (outputs to `dist/`).
- **Happ subscription invariants**: Fixed order `auto-select` → `personal LTE` → `DE, FI, US, CA, PL, IT, RU` (VLESS, Trojan, Hysteria); `(stable)` foreign routes go through the RU cascade, `(speed)` Hysteria 2 connects directly; RU-to-DE is never published. Direct `l3ap/2` routes are injected into `deytt./connect` feeds via `deytt.l3ap_routes`.
