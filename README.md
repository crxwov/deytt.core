# deytt./vpn

Source-available backend, Telegram bot, web frontend, and server infrastructure templates for `deytt./vpn`.

## Structure

```text
deyttvpn/
├── uebot/          # Telegram bot (aiogram 3, subscriptions, keys, Stars/Platega, MTProxy, support)
├── vpn-admin/      # FastAPI admin panel, subscription feeds, Mini App / mobile API, telemetry
├── public-site/    # Public website & Telegram Mini App (/tg/) built with React 18 + Vite + Tailwind + Radix
├── edge-node/      # Portable edge node installer & Docker/native stack (Hysteria 2, Xray VLESS/Trojan)
├── server-configs/ # Nginx, systemd, Xray, Hysteria 2, AmneziaWG, MTProxy, nftables, sysctl templates
├── tools/          # Operational scripts, external probe & alert timer, cabinet deploy/QA helpers
├── docs/           # Architecture, module, database, security, and protocol documentation
└── sync_awg.py     # AmneziaWG peer synchronization with PostgreSQL
```

## Stack & Protocols
- **Bot & Backend**: Python 3, aiogram 3, aiohttp (internal callback bridge), FastAPI, Uvicorn, asyncpg, PostgreSQL, Jinja2.
- **Web Frontend**: React 18, Vite 5, Tailwind CSS 3, Radix UI, Framer Motion (`public-site/`).
- **Payments & Billing**: Telegram Stars, Platega, frozen `checkout_quotes`, dynamic `tariff_price_catalog`, promo codes, referrals.
- **VPN & Proxy Protocols**: AmneziaWG 1.5 / 3.1, Hysteria 2, Xray (VLESS Reality / XHTTP / WS, Trojan WS / TCP), AnyTLS, OpenFlux pilot, Telegram MTProxy.
- **Operations**: Nginx reverse proxy, Arch Linux / Ubuntu / Debian, systemd, nftables / ufw.

## Configuration
Copy each component's `.env.example` to `.env` and fill in your own values before running or deploying:
- `uebot/.env.example`
- `vpn-admin/.env.example`
- `edge-node/.env.example`
- `server-configs/.env.example`
- `tools/external_probe/probe.env.example`

Never commit real `.env` files, private keys, tokens, or production server addresses.

## Documentation
- [Documentation Index](docs/README.md)
- [Module Architecture](docs/MODULES.md)
- [Public Website & Mini App](public-site/README.md)
- [Portable Edge Node](edge-node/README.md)

## Client
The desktop and mobile client lives in [crxwov/deytt.connect](https://github.com/crxwov/deytt.connect).

## License
Distributed under a custom source-available license — see [LICENSE](LICENSE) for full terms.

- **Allowed**: viewing the source code, building and testing locally.
- **Prohibited without permission**: using the code in own projects, launching a VPN service based on this code, reselling or redistributing the code, and using `deytt.` branding/trademarks.
