# Native account API and device boundaries

All account endpoints use `X-TG-App-Token`. `GET /api/tg/sessions` returns only
the authenticated owner's active account sessions with an opaque public `id`,
`label`, `created_at`, `expires_at` and `current`. `POST /api/tg/sessions/revoke`
accepts `{ "session_id": "..." }` and deletes only that owner's matching session.
The next account API call with that session is unauthorized. New logins preserve
other active sessions. Legacy sessions have a generic label because the original
schema did not store device models; no device identity is inferred.

Account sessions and Happ device subscription access are separate controls.
`POST /api/tg/happ/devices/revoke` accepts `{ "device_id": 123 }` and persistently
sets `happ_devices.blocked_at` for the authenticated owner's row. It is idempotent,
does not delete HWID history or change any shared VPN credential. `/api/tg/keys`
returns device `id`, `blocked` and `blocked_at` without exposing raw HWIDs.
A later subscription fetch with the same owner token and `X-HWID` receives HTTP
403, `{ "error": "device_blocked" }`, and `X-Deytt-Device-Blocked: 1`.
The guard runs before all profile formats, including unlimited accounts and
owner-linked legacy client tokens. Repeated refresh cannot silently re-enroll the
blocked HWID. Blocked rows no longer consume the device allowance.
`POST /api/tg/happ/devices/restore` with the same body explicitly restores access.
It locks the owner row in the same transaction as the slot check and device change,
returns `409 device_limit_reached` when full, and is idempotent for active devices.
Foreign owner IDs return `404 device_not_found` for both operations.

The native client must stop using its cached profile when receiving this explicit
response and prevent reconnect until an allowed account/device flow succeeds.
The UI must say "block subscription access on next refresh", not "active tunnel
terminated"; the API explicitly returns `active_tunnel_terminated: false`.
Requests with a different or missing HWID and exported credentials are not
cryptographically bound to the physical device. This is a client subscription
control, not a server-side ban of an already exported shared tunnel credential.
No bulk key rotation or per-device VPN keys are introduced.

`profile.subscription.traffic_total_bytes` sums stored counters for active clients,
using the same scope as `Subscription-Userinfo`. `traffic_used_bytes` remains the
existing subscription quota field. These metrics must not be displayed as though
they represented the same period.

Price quotes: `custom` accepts devices 1..10 and months 1..36; `add_time` accepts
months with the current device count; `add_devices` accepts `extra` with total
at most 10 and prorates the remaining days. Infinite subscriptions cannot be
extended. All checkout prices and eligibility remain server-controlled.

Deployment must include the existing support-message migration and support routes,
plus mobile diagnostics registration. September 26 read-only inspection found
running production still returned 405 for GET support and 404 for probe download.
Legal aliases `/privacy/` and `/terms/` redirect to existing `/info/` sections.

## Official Happ mechanisms and scope

Happ supports managing devices of one shared subscription. The earlier claim that
multiple VPN keys were necessary for that user-facing function was too broad.
The [provider API](https://docs.happ-proxy.com/getting-started/api) documents
`list-hwid` and `delete-hwid` for an InstallID; `update-install` status 5 disables
the entire limited link. These operations require a provider account/auth key.
This project currently uses its local HWID table, not provider InstallID APIs.
No provider setup, purchase or external device mutation was performed.

The [remote controls](https://docs.happ-proxy.com/ru/getting-started/remote-push/controls.md)
can target a subscription refresh to up to five HWIDs, require Pro/Enterprise,
and normally arrive in 1-15 minutes. Official docs do not promise that deleting
a HWID immediately kills an existing connection or permanently bans re-addition.
Our local persistent block specifically prevents re-enrollment of the same HWID.

Separate stronger guarantee: terminating an already established tunnel with no
cooperation from the client needs protocol-level enforcement. Installed primary
Xray 26.3.27 (`d2758a0`) RemoveUser removes authentication entries; it does not
cancel ordinary established relay contexts. Shared process restart affects other
users. Hysteria supports [POST /kick](https://v2.hysteria.network/docs/advanced/Traffic-Stats-API/)
by auth identity, but legacy shared identity does not identify one physical device.
These limitations do not prevent the HWID subscription control implemented above.


## Separate deytt.connect allowance

Every active VPN account has one mobile slot (Android, iOS, iPadOS) and one
desktop slot (Windows, Linux, macOS) in deytt.connect, in addition to its Happ
allowance. `deytt_app_devices` is keyed by `(tg_id, device_class)`; a phone does
not occupy the computer slot, and a computer does not occupy the phone slot.
App enrollment never occupies, deletes, or changes `happ_devices` rows.
Repeated imports with the same installation HWID reuse its slot. A different
installation in the same category receives HTTP 409 `app_device_limit_reached`;
reinstallation with the same known device model can reuse that category's slot.
Explicitly blocked app rows remain denied and cannot re-enroll.

Logging out revokes the authenticated session and releases its associated
unblocked app slot. Revoking that session from the account profile has the same
effect. The other category's session-bound slot and Happ devices remain intact.
Legacy app rows without a session binding are released only when the owner has
no active sessions left, so the server never guesses which installation belongs
to a revoked session. Logout preserves the local installation ID.

The Telegram bot's main-menu Devices button lists Connect installations and
Happ devices separately by product. Selecting a Connect phone/computer opens
its details; Disconnect then Confirm releases only that owner's selected
unblocked installation and revokes its bound owner session. An opaque identity
includes the installation creation time, so stale confirmation buttons cannot
release a replacement installation. Account/device blocks are preserved.
The other category and Happ rows are unchanged. A shared cross-category session
is rejected rather than signing out another device.

For legacy unbound installations, this explicit owner selection releases only
the selected slot; unidentified old sessions remain valid until their own
logout/expiry. The bot never invents a session association. Neither session
revocation nor slot release guarantees immediate termination of an already
established or offline saved VPN tunnel. The confirmation and result explain
that limitation; retry login on the new installation after releasing the slot.

Native subscription requests send `X-Deytt-Client: deytt-connect`, stable `X-HWID`,
device metadata, and `X-TG-App-Token`. Every refresh requires an unexpired session
owned by the subscription owner; User-Agent/marker alone never grants the extra
allowance. A missing/expired session returns 401 `session_expired`, a foreign
session 403 `session_owner_mismatch`, missing identity 400
`device_identity_required`, an unsupported OS 400 `device_platform_required`,
and inactive entitlement 403 `subscription_inactive`.
The Android client offers re-login after session expiry, preserves identity and
shows a specific slot-limit error. Request credentials must not follow redirects
or be sent to untrusted hosts.

Allocation uses the same transaction connection and locks the owner row before
checking/inserting; the composite primary key independently enforces one slot
per category.
HWID identifies an app installation, not cryptographically attested hardware;
exported shared tunnel credentials retain the existing device-control limits.
