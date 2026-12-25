# Telegram cabinet

The shared account skin is scoped by `deytt-cabinet-theme`; tokens and bundled
Connect typography live in `public-site/src/cabinet.css`. Account authentication,
checkout and QR overlays share the native `AccountDialog`. `tools/deploy-cabinet.sh`
publishes the website account entry and Telegram together, verifies public
marketing documents remain byte-identical, and rolls back the account entries
and nginx configuration on failure.

The default Telegram entry at `public-site/tg/index.html` builds alongside the
site and renders the same React cabinet. It verifies the current Telegram
launch through `/api/tg/auth` and keeps the returned session in memory.
The bot-specific tools remain available at `/tg/legacy.html`; their editable
UI modules live in `tools/miniapp-ui/`. Both entries share
the existing `/api/tg/*` contract; pricing, entitlements, device limits and
server-side Telegram signature verification remain authoritative.

## Interface

- Three primary destinations: subscription, connection, account.
- The subscription shows actual entitlement, renewal and device allowance.
  Active client-key count is not presented as physical device usage.
- Connection has a Happ/AmneziaWG selector and one visible app panel; import,
  copy, device metadata and traffic remain available. Choice persists in memory.
- Promo, referral, bot settings and key reset are secondary actions. Reset still
  requires an explicit confirmation. Support and legal links remain reachable.
- The selected access direction uses a blue entitlement surface, monochrome
  renewal action, soft secondary surfaces and compact icon selection indicators.
  UI type uses the client's Inter Tight, with its Unbounded wordmark, served as
  local WOFF2 subsets (about 133 KiB combined). Original SIL OFL notices are
  included and deployed. Latin/extended Latin/Cyrillic use the bundled UI font;
  other glyphs retain system fallback.
- User-supplied React Bits MoltenMetal shades the subscription surface;
  LineWaves sits behind the connection heading. Their shaders use a shared
  local OGL bundle and a DOM lifecycle adapter; no React migration is needed.
  Each effect animates for at most six visible seconds per launch, at 30fps
  with DPR capped at 1.25. Hidden/offscreen motion pauses. Reduced motion
  renders one static frame; data saver skips GPU decoration. Unsupported or
  lost WebGL leaves the static readable surface. Canvases ignore pointer
  input, and removed/failed surfaces release observers and GPU resources.
- Appearance is saved separately from the public site. Session tokens stay in
  memory, and each launch authenticates its current Telegram payload.
- User-supplied ClosingPlasma adds a theme-aware account surface. It uses the
  same bounded lifecycle and static fallback. Shader math clamps fractional
  powers and uses defined smoothstep bounds; theme changes repaint even with
  reduced motion enabled. Account rows, grouped actions and owned avatar
  fallback share the cabinet typography and spacing.

## Customer bot coverage

| Bot workflow | Cabinet destination |
| --- | --- |
| Subscription, preset/custom plans, renewal and device upgrades | Subscription and payment; combined upgrades use exact bot tariff codes |
| Optional AWG quota and proxy bundles, standalone proxy purchase | Plan add-ons and traffic/proxy calculator; authoritative server quote |
| Key generation, Happ import/copy, AWG 1.5/3.1 imports, scoped reset | Connection and keys/apps; server-issued import pages select actual servers |
| Happ devices and active login sessions | Account or subscription device shortcut; current-session revocation ends the cabinet session |
| Included self-proxy grant and traffic | Traffic/proxy; owner eligibility and historical grant limit remain server-side |
| Promo, referrals, four bot languages and three bot banner themes | Subscription promo, account referral/settings; cabinet appearance is separate |
| Support creation/replies/closing and ticket history | Account support; owner-scoped newest 50 tickets, safe message rendering and retained failed drafts |
| Five FAQs, two protocol guides, payment support and legal/about links | Account help/about and support |
| Registration and confirmed account deletion | Explicit native bot transition, with `/forget_me` command copy and explanation |

Admin tools remain restricted to their existing admin interface. Trial claiming
and payment receipt history do not exist as customer bot workflows and are not
invented here. Integration tests use synthetic accounts and payment data.
The authenticated API-to-bot bridge reuses existing key helpers and returns
counts only. A bounded per-owner queue serializes cabinet generation/reset,
native bot key callbacks and confirmed profile deletion, then rechecks owner
eligibility. Slow or failed provisioning can be partial; the interface asks to
refresh keys and never automatically retries destructive reset.

## Interaction and failure handling

The SDK loads asynchronously; hash-based auth fallback is replaced when the
native SDK becomes available. Concurrent boot is deduplicated. Price requests
use per-card revisions and disable purchase until the latest quote succeeds.
Post-payment sync is serialized and bounded; only entitlement changes confirm
pending Stars payment. Traffic updates never count as payment fulfillment.
Profile refresh preserves unfinished price selections when entitlement is
unchanged. Failed requests restore controls and provide visible errors/retry.
Clipboard fallback reports failure accurately. Notifications pause dismissal
while hidden. Keyboard focus, labels, 44px targets, touch feedback and reduced
motion are supported.

## Design references reviewed

All 15 skills and their companion documents in
[emilkowalski/skills](https://github.com/emilkowalski/skills), revision `2d22863`,
were read. Application to this existing vanilla web product:

| Module | Use |
| --- | --- |
| emil-design-eng | Component cohesion, press feedback, timer edge cases |
| animate | Purpose/frequency gate; bounded CSS press response |
| find-animation-opportunities | Select feedback; keep navigation and data updates immediate |
| improve-animations | Audit existing motion and prioritize necessary fixes |
| review-animations | Easing, interruption, properties, reduced motion |
| animation-performance | Opacity-only skeleton and bounded GPU introduction; offscreen pause and disposal |
| animation-vocabulary | Precise press/feedback terminology |
| apple-design | Hierarchy, predictable back navigation, system typography |
| mobile-native | Viewport, touch, keyboard, safe area, input-size safeguards |
| break-ui | API fixtures with long, missing and emoji names; empty/error states |
| pick-ui-library | CSS/native DOM suffice; preserve the existing stack |
| ask-sonner | Transfer notification lifecycle rules to existing DOM implementation |
| prototype | Three isolated working directions; selected access direction refined and integrated |
| animate-expo | Transfer mobile interaction principles; native runtime is not used |
| write-swift | Transfer async-state discipline; no Swift source exists in this surface |

[Material bottom navigation](https://github.com/material-components/material-components-android/blob/master/docs/components/BottomNavigation.md)
and [common buttons](https://github.com/material-components/material-components-android/blob/master/docs/components/CommonButton.md)
inform destination indicators, icon/label pairing and action hierarchy.

## Verification and delivery

`tools/qa-miniapp.cjs` uses Playwright with synthetic API and SDK responses.
Run `node tools/qa-miniapp.cjs` with Playwright on `NODE_PATH` and Edge installed,
or set `BROWSER_EXECUTABLE`. `QA_OUTPUT` selects a local evidence directory.
`QA_MATCH` narrows cases; `QA_BASE_URL` can check served assets while API and
Telegram SDK requests remain intercepted with synthetic responses.
The suite never contacts the production API or charges a real payment.

Layout checks cover 320/390/768/1280px, light/dark mode, navigation, fallback/late
SDK, storage restrictions, subscription states, quote races, profile refresh,
promo, failures, referral, reduced motion and worst-case names. Browser results
do not establish actual Telegram WebView behavior or provider settlement.
The attempted USB phone-preview launch was rejected by automatic approval
review (`blocked by policy`); hardware acceptance remains unverified.

Deploy `tools/deploy-miniapp.sh` on the active public origin for `deytt.space`
(DE as verified on 2026-11-27), from a clean checkout of GitHub main. Set
`MINIAPP_WEB_ROOT` to the active nginx document root (`/var/www/deytt-nl` on DE).
It installs immutable assets before atomically switching the HTML, keeps a
backup, checks live hashes and service health, and rolls HTML back on failure.
Old assets remain available to previously loaded clients.

Effects build sources live in `tools/miniapp-effects/`. Run `npm ci` then
`npm run build` there to generate the content-hashed bundle and update its
entry reference. OGL `1.0.11` and esbuild `0.28.2` are pinned in the lockfile.
React Bits and OGL notices are deployed in `cabinet-effects-LICENSE.txt`.
The sources were supplied by the user; duplicate LineWaves instructions
produce one implementation. The adapter corrects LineWaves' reversed
smoothstep and bounds its field blend for consistent GPU behavior.

Refined visual source `9ebbd57` was deployed on 2026-10-14. The live entry and
nine assets match source SHA-256 values; all four WOFF2 faces load, mobile
browser gate has no overflow or page errors, and service health checks pass.
Local synthetic acceptance passed 36 cases. Production HTML backup:
`/home/deploy/.deploy-backups/miniapp-20261014T171725Z`.
The isolated prototype server is stopped. Automatic approval review rejected
deleting its temporary local directory (`blocked by policy`), so the harness
and screenshots remain outside the canonical repository and runtime.

User-supplied shader integration `d416017` was subsequently pushed/deployed.
Acceptance: 43 functional/GPU cases, 10 targeted final-palette cases and three
live-asset shader/fallback/preference cases with intercepted synthetic API/SDK.
Entry and eleven served asset hashes match source; live fonts/gate and service
health pass. Backup: `/home/deploy/.deploy-backups/miniapp-20261014T174107Z`.
Physical Telegram WebView and real settlement remain unverified.

Customer workflow completion source `de4576c` was pushed; scoped deployment
diagnostics were hardened in `e36fa13`. Both bot/API and static cabinet were
published on 2026-10-14 UTC (2026-10-15 local). All fifteen changed runtime
modules and the entry plus eleven served resources match committed source.
Both services are active. Ten safe plumbing checks verify configured bridge
authentication and reject absent owners before any account/key operation.
Acceptance: 169 API tests, 89 focused bot tests plus fifteen subtests, 29
deployment guard/rollback/diagnostic tests, and all 55 browser cases against
served assets with intercepted synthetic account/payment/SDK data.
Preview devices, support/history and plasma/theme interaction also pass.

Backend backup: `/home/deploy/.deploy-backups/miniapp-backend-20261014T192117Z-wtu6ad1m`.
Static backup: `/home/deploy/.deploy-backups/miniapp-20261014T192157Z`.
The first scoped backend attempt restored exact files after a post-install
failure; its precise cause was not retained. Added phase diagnostics preserve
sanitized failures before rollback; the next attempt and final health checks
passed. A live browser test's early proxy-button lookup was corrected to wait
for its asynchronous form. No actual key provisioning or payments were used
for acceptance. Native Telegram WebView/provider settlement remain unverified.

For this fixed-baseline delivery, run `tools/deploy-miniapp-backend.sh --check`
before the backend helper, then `tools/deploy-miniapp.sh` for static assets.
The backend helper refuses unverified runtime drift, backups exact files, and
restarts only `uebot` and `vpn-admin`. A future delivery must verify/revise its
fixed baseline rather than weakening drift guards.
