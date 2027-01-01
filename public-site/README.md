# public-site (`deytt.space`)

React 18 + Vite web frontend and Telegram Mini App (`deytt.space` and `deytt.space/tg/`), served directly by Nginx (`nl-site.conf`) separately from `vpn-admin/`.

## Structure

```text
public-site/
├── index.html                  # Main SPA entry
├── tg/index.html               # Telegram Mini App entry (/tg/)
├── src/
│   ├── App.jsx                 # Client routing & modals
│   ├── pages/                  # HomePage (with protocols/open-source block), ConnectPage, NetworkPage, TariffsPage, FaqPage
│   ├── components/             # AuthModal, CheckoutModal, CabinetConsole, ui/* (PacketInspector & RoutingSimulator removed)
│   ├── data/                   # siteData.js
│   └── lib/                    # tariffs.js (first-month & renewal pricing), connectDownloads.js, utils
├── public/                     # Static favicon & logos
├── scripts/                    # *.test.js / *.test.jsx, sync_connect_releases.py, prune_connect_releases.py
├── vite.config.js              # Builds site + tg entries into dist/
└── package.json                # React 18, Vite 5, Tailwind 3, Radix UI, Framer Motion
```

## Commands

```bash
npm install
npm run dev      # Dev server on port 4174
npm run build    # Production bundle into dist/
```

## Release Mirror Scripts
- `scripts/sync_connect_releases.py`: syncs verified `deytt./connect` APK and Windows MSI packages and updates `update.json` (including detached Ed25519 `windows_msi_signature`) under `/var/www/deytt-nl/connect/releases/`.
- `scripts/prune_connect_releases.py`: retains only the latest and previous release artifacts per platform.
