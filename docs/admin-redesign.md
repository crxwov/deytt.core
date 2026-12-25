# deytt./vpn admin redesign

Status: review proposal; implementation is delivered in small, reviewed GitHub pull requests. This document describes the intended end state. Existing routes and data contracts remain authoritative until their replacement PR is merged.

## Goal

Give the VPN owner one dependable place to understand customer access and network health, resolve common support problems, and perform guarded infrastructure operations. Build on the current FastAPI, PostgreSQL, Jinja and browser JavaScript stack. Target 10,000 accounts. Keep technical documentation concise in English. Use Russian-first interface copy consistent with the site's lowercase brand style.

The owner approves network changes. Automatic work may collect evidence, detect a problem, and propose an action; it does not independently restart, block users, edit routes, publish releases, or change payment grants.

## Current feature and data map

| Area | Current source and behavior | Audit finding / target |
|---|---|---|
| Overview | `operations/dashboard.py`, dashboard API and template | Registration, payment counts, expiring subscriptions, server/client counts and a live usage view. Payment value by currency and a complete service-health picture are not shown. Show source, freshness, failure and coverage for every metric; distinguish a current connection from recent traffic. |
| Users | `user_security.py`, `users.html`, user detail and renewal routes | User search/filter/export, block/unblock, key reset, forget, user roles, renewal list and details exist in separate screens. Consolidate around one linked user record and history; retain deletion/forget safeguards. |
| Access and credentials | `clients/*`, `subscriptions.py`, client and Happ install templates | Create/delete clients, inspect/download credentials, export clients, attach an eligible client and generate Happ subscription data. The creation form labels the Happ subscription as Hysteria 2. Present subscription, product access, protocol credential, device and session separately. |
| Legacy `auth_hash` | `tg_users.auth_hash`, bot helper definitions | The admin screen and generation/revoke APIs are retired after a repository-wide consumer check found no runtime callers. The column, historic values and helper definitions remain for recovery compatibility; no `invite_code` or credential cleanup is included. |
| Commercial | promo routes/templates, campaign routes and shared `payments` table | Promos and campaign links/clicks exist. Payment rows distinguish Stars from Platega via the charge identifier prefix, but the shared row amount field is an integer and dashboard displays counts, not a verified multi-currency ledger. Do not calculate revenue until amount units/currency are verified with each provider. |
| Profiles and Telegram proxies | profile routes and `tg_proxies/*` | CRUD, per-key controls, node configuration, sync/bootstrap and traffic refresh already exist. Retain their server-side validation and existing integration contracts. |
| Servers and operations | `operations/servers.py`, `server_provisioning.py`, `ops.py`, health and availability routes | Server setup, service checks/restarts, probe controls and Xray sync exist. Provisioning progress is process-local and disappears on restart. Replace new/expanded operations with persisted, idempotent jobs and verified recovery. |
| Logs and support | `operations/logs.py`; bot and Mini App support routes | The admin has a filterable journal. Tickets/messages are stored and shared with bot/Mini App workflows, but there is no full support inbox in the admin navigation. Reuse the shared ticket/message records rather than creating a second thread store. |
| Traffic | `usage_tracker.py`, protocol stats and `client_traffic_counters` | Per-source checkpoints preserve lifetime and current-month byte totals. This is not a daily/hourly history. “Online” may mean that a counter changed in the previous 15 minutes. Start new history with the verified collector; label actual presence separately. |
| Devices and application quality | `happ_devices`, `deytt_app_devices`, known-device rows and external probe history | Device identity, OS/model and last-seen information exist. A native route-quality probe reports bounded latency/availability. Release version, general error events, download attribution and install counts are not a complete server-side event stream. Add versioned, privacy-limited client events; distinguish an app probe from a VPN connection and a download from an installation. |
| Administration security | `clients/auth.py`, database session repository, security middleware and shared route guards | Login uses bcrypt, a database-backed rate limiter, CSRF token and a hashed session token. The session/cookie lifetime is seven days, `logout` accepts GET, CSP allows inline scripts, and the admin account model is a single `is_admin` flag. No MFA or staff permission roles were found. Add TOTP, short inactivity/absolute expiry, step-up checks, owner/support/network-viewer permissions and tamper-resistant admin auditing. |

Current shared data includes `tg_users`, `clients`, `servers`, `payments`, `user_actions`, `tickets`, `support_ticket_messages`, `happ_devices`, app-device tables, `client_traffic_counters`, `external_probe_history` and campaign click records. `user_actions` contains product/operator events; it is not a dedicated administrative audit trail. The public site currently links to release files; a request/download count from web access logs must not be labelled a person or installation.

## Current presentation audit

The shared template loads admin-v8.css, with a dark charcoal default, warm muted accent colors, and a light theme. The shell already has a sidebar, mobile menu/overlay, skip link, and a Ctrl+K command that searches sections; it is not yet global customer search. Static assets also contain earlier admin-v3 through admin-v7 styles, while the shared template references admin-v8. Verify all template, CSS, and browser callers before deleting legacy files.

Keep the recognizably restrained palette and both themes, then rebuild hierarchy and density around real operations: aligned tables, source/freshness labels, accessible status text, and one clear severity color per state. The protected admin screens have not been visually inspected in an authenticated browser; the source-level layout contracts and static mockup are review artifacts, not screenshot approval.

## Existing route and action inventory

The admin router is mounted under /admin. This inventory is based on route registration and source review, not a live authorization or browser certification.

| Existing surface | Current route family | Decision for redesign |
|---|---|---|
| Sign-in/session | /admin/, /admin/login, /admin/logout | Retain sign-in; add MFA and staff identity. Replace the state-changing GET logout with POST plus required CSRF. |
| Dashboard and renewals | /admin/dashboard, /admin/renewals, dashboard stats and CSV exports | Rebuild overview and expiry queue; retain exports only with explicit role, audit and safe CSV handling. |
| Client/access records | /admin/clients, /admin/client/{id}/config, /admin/client/{id}/vpn-key, client add/delete, client stats/IP history, search and exports | Merge into the user/access record. Treat config and vpn-key reads as secret disclosure; require the protected reveal flow and audit. Keep destructive actions reasoned and reversible where the protocol permits. |
| Users and legacy hashes | /admin/users, /admin/tg-users, /admin/tg-users/{id}, user export/role/block/unblock/reset/forget/attach-client | Users/access flows are consolidated in stage 4. Legacy hash UI and admin routes are retired; DB values and bot helper definitions remain for historic recovery. |
| Sales/content | /admin/promos, promo/profile APIs, /admin/marketing, campaign creation/image/generation | Keep supported promo and campaign workflows; add previews, impact counts, auditable changes and idempotent grant reconciliation. Validate monetary units before revenue reporting. |
| Network | /admin/profiles, /admin/tg-proxies, proxy/node CRUD, sync/stats refresh/bootstrap, /admin/servers, service checks/restart/provision/jobs, /admin/availability, probe settings, /admin/ops, health and Xray sync | Keep bounded allow-listed operations; move long-running tasks to durable jobs. Require preflight, explicit confirmation, verification and rollback for changes. |
| Logs/data exports | /admin/logs, logs CSV, client/user/renewal CSV exports | Retain searchable operational history and useful exports. Apply role checks, redaction, export auditing and retention rules. |
| Internal/public compatibility | /admin/api/internal/* bot integration; public /sub/*, /amnezia/*, /api/tg/*, /api/hysteria-auth, /api/external-probe/*, /go/* and speed-measurement routes | Keep outside the new staff-only navigation. Preserve each integration's own authentication and response contract; include them in regression checks before route retirement. |

### Confirmed security and operations findings

- Admin pages and APIs currently use a mixture of db.check_auth and _admin_api_guard; the latter enforces the single admin role and CSRF for writes. This is not yet per-action staff authorization. Route-level tests must confirm coverage for every export, mutation, secret read and node operation before replacement.
- The logout handler accepts GET and deletes a session without requiring a CSRF token. Replace the GET link with a POST form and mandatory CSRF validation.
- Историческая находка аудита: административные GET раскрывали конфигурации, VPN-ключи и auth_hash. В stage 3 чтения секретов получили повторную проверку и аудит; в stage 4 удалён экран hash-управления, а конфигурация выдаётся только через защищённый маршрут.
- Server-control code already pins/rejects unknown SSH host keys through ExpectedHostKeyPolicy; preserve and test that behavior. The server UI/provisioning request defaults the SSH account to root; do not carry that implicit default into the new workflow. Require an explicitly approved node identity and constrained operations.
- /admin/api/internal/* contains bot-facing methods authenticated by a separate internal token. Do not replace that contract with browser cookies or expose the token to admin UI code.
- Source review and 38 focused tests do not certify IDOR boundaries, every mutation path, protected-page rendering in a browser, live node effects, or existing production data. These remain explicit pre-merge checks for their relevant PRs.

## First screen layout contracts

These are low-fidelity layout specifications for the three first implementation screens. The standalone visual mockup is [admin-redesign-mockups.html](admin-redesign-mockups.html); all displayed values are synthetic and it has no production API connection.

| Screen | Desktop composition | Phone behavior | Key interaction |
|---|---|---|---|
| Overview | Persistent narrow navigation; top bar with global search, period and freshness; full-width incident/action queue; two-column health and business summary; dense node/traffic table; recent audit/job feed. | Search and urgent queue first; summary values become compact rows; tables become labeled node/user rows with filters in a sheet. | Every count opens the same filtered list; each source shows age and coverage, and failed sources stay visibly unavailable. |
| User record | Breadcrumb and identity header; access state and expiry beside guarded actions; tabs for access/devices/traffic/payments/app issues/support/history; traffic table and event timeline. | Identity and access state stay pinned above a horizontally scrollable tab strip; destructive and secret actions stay in a labeled action menu with full-width confirmation. | Mutations show affected access/nodes and reason; secret reveal requires a fresh security check and logs only metadata. |
| Server record | Region/role and health header; protocol service table; capacity and user-traffic panels; certificate/route/sync checks; bounded operation queue with job state. | Health and urgent faults first; protocol checks are stacked; operations display preflight and impact before a full-width confirmation. | A network operation displays target, impact, backup state, progress, verification and rollback result in one persistent job view. |

## Target experience

Use a quiet, compact operations console with desktop tables, readable hierarchy, a keyboard-accessible global search, saved URL filters, and useful mobile cards for the owner/support tasks. Retain light and dark themes. Do not keep decorative/unsupported status indicators. Every data panel has loading, empty, error, stale and partial-coverage states.

### Overview

1. Top bar: global search, selected period, data freshness, owner profile.
2. Action queue: payment/access mismatch, unavailable node, expiring service item, failed job and open support incident.
3. Business counts: active subscriptions, new users, expiring accounts and paid operations, with explicit currency/source.
4. Network: regional service health and user traffic with drill-down to node and user.
5. Recent changes: security and operational audit events plus job failures.

### User record

1. Identity and access state, expiry, entitlements, block reason and one-click copy of the internal ID.
2. Actions for extend, plan/allowance change, suspend/restore, revoke a selected device/session and reissue a selected credential; sensitive values are revealed only on explicit protected action.
3. Linked tabs for products/credentials, devices/sessions, traffic, payments/grants, app events, tickets and full timestamped history.
4. Every mutation shows affected products/nodes, asks for a reason where access changes, reports partial failure, and writes an admin audit event.

### Server record

1. Role, region, protocols, current health and last successful check.
2. CPU/memory/disk/network capacity and external provider quota, separate from VPN-user traffic.
3. Per-protocol service, certificate, route, synchronization and endpoint checks.
4. A bounded action panel for supported operations. Preflight, impact, backup, job progress, verification and rollback belong to the same operation view.

The new dashboard, user and server screens are the first interactive visual slices; inspect at desktop and mobile widths, light and dark theme, before widening the system to the remaining pages.

## Architecture and contracts

- Keep FastAPI, PostgreSQL, Jinja and existing browser JavaScript. Extract reusable business operations from HTTP routes so admin actions and existing bot/client paths use the same rules.
- Separate staff accounts and permissions from Telegram user roles. Initial roles: owner (all), support (users/tickets and restricted device actions), network operator (diagnose/run approved network operations), viewer (read-only, no secret disclosure). Critical operations remain owner-only until individually reviewed.
- Persist admin audit events with actor, action, target, reason, request/job ID, result and timestamp. Exclude credentials, subscription URLs, keys, session tokens and raw app exception text. Log access to revealed secrets and exports.
- Persist long-running operations in PostgreSQL. Each has an immutable request, initiating actor, guarded status transitions, progress, sanitized result and idempotency key. On restart, reconcile the job against actual node state before resuming or reporting completion.
- Add versioned, bounded app-event ingestion authenticated by the existing app session. Permit only stable event codes and release/platform metadata; redact headers/secrets and deduplicate retries. Existing Android locally stores subscription-load diagnostic codes; first delivery should upload only approved codes, never exception text/profile URLs. Add the corresponding Windows event client in a separate `deytt.connect` PR.
- Keep lifetime/month counters as established totals; add bounded minute/hour/day aggregates only after source identity and byte-direction semantics are verified. Distinguish app/device presence, protocol connections, recent counter movement and site downloads.
- Keep public subscription endpoints and Happ ordering compatible. A new edge cannot publish without the required Trojan endpoint. Do not add a partial-list fallback.
- All admin mutations use shared authorization/CSRF checks. Add login MFA, one-time recovery codes, session/device revocation, strict Content Security Policy without inline script, validated SSH host keys and preflight/rollback for network changes.
- Times are stored in UTC and rendered in `Asia/Yekaterinburg`. Preserve historic payments and raw customer-data policy; do not delete them under telemetry retention rules.

## PR sequence

Each implementation slice gets its own `crxwov/` branch from the latest merged `origin/main`, with a focused GitHub PR. Merge gates remain explicit: the next dependent branch starts from the updated `origin/main` only after its prerequisite PR is reviewed and merged.

1. `admin-audit-design`: this source/data/security map and acceptance spec.
2. `admin-shell`: new shared shell, navigation, overview, and responsive states.
3. `admin-security-jobs`: staff accounts/roles, MFA/session protections, audit, durable jobs and job API.
4. `admin-users-access`: consolidated users/access/Happ flows; retire the misleading hash screen/API after recovery compatibility is demonstrated.
5. `admin-telemetry-api`: bounded traffic history, app-event schema/ingestion, aggregates and attribution.
6. `connect-android-telemetry`: Android event emission against the merged admin API, separate PR in the Android/Windows client repository.
7. `connect-windows-telemetry`: Windows event emission, separate PR in that repository.
8. `admin-network-operations`: persistent server provisioning, approved config/service operations, preflight, verification and rollback.
9. `admin-commerce-support`: payment reconciliation, support inbox, tariffs/allowances, promotion controls and notifications.
10. `admin-retire-legacy`: remove superseded admin routes/templates/styles after search confirms there are no active callers.

Every PR updates this spec/operations reference only where behavior actually changes. Commit summaries are Russian, small and scoped. Do not merge, release, deploy or touch production data as part of local validation.

## Acceptance checks

- Existing route/security baseline passes and each new protected page/API rejects unauthenticated or underprivileged requests.
- MFA enrollment/recovery, session expiry/revocation, CSRF, export authorization and admin audit redaction are covered by focused tests.
- Repeating an access/payment/job operation does not grant twice; an interrupted server job remains visible and does not claim success without a live check.
- Test Stars and Platega records separately before showing monetary totals or applying corrections.
- Compare controlled traffic at source and destination to prevent missing or duplicated relay counters; exercise counter reset, node restart, delayed/missing samples and month boundary.
- App events never contain tokens, URLs with secrets, visited-site data or unbounded exception text. Old app versions report an explicit coverage gap.
- Exercise the Happ subscription through an authorized test token, confirm exact required ordering and ensure invalid config fails visibly; never expose the token in logs.
- Exercise owner/support/operator/viewer workflows at desktop and phone widths, with keyboard navigation, both themes and stale/error/empty states.
- Before each production rollout, verify backup, affected-service scope, health and rollback. No real-user key/payment operation is a test fixture.

## Implementation references

- [Happ Provider ID](https://www.happ.su/main/ru/dev-docs/provider-id) — optional device source; do not equate periodic presence with a live VPN connection.
- [Hysteria 2 Traffic Stats API](https://v2.hysteria.network/docs/advanced/Traffic-Stats-API/) — protocol byte and connection counters.
- [Xray Statistics](https://xtls.github.io/en/config/stats.html) — separate traffic counters.
- [OWASP Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html) and [Logging Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) — MFA/step-up and audit controls.

## Deferred until evidence or a separate explicit choice

- Purchasing VPS or creating new financial obligations through a provider API.
- Arbitrary shell/terminal access from the web application.
- Website history, content inspection or invasive app telemetry.
- Control of private Happ provider internals without a documented supported API.
