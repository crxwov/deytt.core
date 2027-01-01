# Managed OpenFlux Cups pilot

Status: implementation awaiting root deployment review and connected-phone acceptance.
No normal subscription format, RU+DE route, Xray or Hysteria service is replaced.

The unit permits AF_NETLINK for unprivileged local-interface discovery used by
the worker's egress deny policy. A transient DE sandbox probe confirmed that
excluding this address family blocks discovery. The capability set stays empty.

## Authorization and profile contract

`GET /sub/token/{account_token}?format=openflux` requires `X-Deytt-Client:
deytt-connect`, an unexpired owner `X-TG-App-Token`, Android device headers and
the existing independent mobile allowance. A bare account subscription key is
never accepted. Blocked devices/accounts, expired/proxy-only entitlement and
foreign sessions fail before controller calls. A usable worker profile must
exist before a new allowance is recorded; entitlement and session are checked
again after room provisioning. The optional format returns sanitized HTTP503
on disabled/misconfigured/unavailable controller; standard formats are unchanged.

Response:
```json
{"version":1,"profiles":[{"id":"openflux:DE","country":"DE","label":"германия","expires_at":1900000000,"secret":"32_RANDOM_BYTES_RAW_URL_BASE64","context":"deytt-openflux-v1:48_RANDOM_HEX","transports":[{"type":"cupsonline","name":"cupsonline","url":"PACKED_ROOMS","priority":100}]}]}
```
`PACKED_ROOMS` is unpadded URL-base64 of a JSON array containing1–4 distinct
canonical lowercase UUID room identifiers. There is no Direct transport.

One profile, random secret, random stable context, room set and worker belongs
to each existing authenticated installation. Device/owner/session identities
on DE are domain-separated HMAC-SHA256 values; raw Telegram IDs, session tokens,
HWIDs and subscription tokens are never sent there. Reinstall allowances use
the existing stored device identity. A new login session for the same install
first revokes its former cryptographic channel. Same-session repeats renew the
1800-second lease with the same worker/key/context/rooms. Android renews while
selected before expiry. Renewal is bounded by current session/subscription expiry.

## Internal controller and helper

The controller binds only `127.0.0.1:18790`. Existing DE nginx TLS must proxy
exactly four routes under `/internal/openflux/v1` from
`server-configs/openflux-nginx.locations.conf`; all require a random backend-only
bearer, normal verified TLS and optional source ACL. No public app can call it.
Access logging is disabled on these routes; never place secrets in URLs.

* `POST /lease`: `{device_id,owner_id,session_id,expires_at}`; opaque identities
  are64 lowercase hex characters. Returns the full profile envelope.
* `POST /confirm`: `{device_id,owner_id,session_id}` after backend enrollment.
* `GET /leases`: metadata only, no secret/context/room identifiers.
* `POST /revoke`: `{owner_id,session_id?}` or `{device_id}`; terminates and reaps
  workers before acknowledging. Session revocation cannot target a later login.

Fresh unconfirmed reservations expire after90 seconds. This permits room setup
before DB enrollment without the reconciler killing a legitimate in-flight
request. Logout/session revoke hooks act immediately, including reservations.
The backend rechecks authoritative account/device/session/entitlement every15
seconds and revokes confirmed invalid/shortened leases. If backend/controller
communication fails, the controller's independent1-second expiry sweeper remains
authoritative; maximum stale access is the remaining lease (at most30 minutes).

Helper argv is exactly `openflux-exit --config PRIVATE_JSON_PATH`; no shell,
secret arguments, credentials in inherited environment, or arbitrary commands.
The private JSON is the profile plus `version:1`. An empty URL asks the helper
to provision rooms. One stdout line at most1024 bytes acknowledges readiness:
`{"ready":true,"rooms_url":"PACKED_ROOMS"}`. All later stdout is drained and
stderr discarded. Native startup/creation deadline is45 seconds, controller52,
backend55, nginx60. The helper validates initial expiry; the controller owns
ongoing expiry/revocation so in-place renewal does not disconnect workers.

State lives in systemd's canonical private `/var/lib/private/deytt-openflux`,
directory0700 and atomic files0600. `StateDirectory=deytt-openflux` remains in
the unit; with `DynamicUser=yes`, `/var/lib/deytt-openflux` is a systemd symlink.
The controller deliberately rejects symlink state roots, so its environment
uses the canonical private path. Verify traversal from the service's own
DynamicUser mount namespace during deployment, rather than testing as root
outside the unit. Restart preserves profiles but does not start workers until
a fresh authorized request. On service stop/crash systemd kills all children.

## Reviewed deployment procedure

Use a clean checkout of GitHub `main` on both hosts; do not deploy the dirty original
backend checkout or copy source with SCP. Root owns final deployment after tests.

1. Build pinned Linux helper and verify its SHA256 against the local artifact.
   Install it root-owned/executable at `/opt/deytt-openflux/openflux-exit` from
   the reviewed canonical source/build; preserve existing VPN services.
2. Create `/opt/deytt-openflux/venv`; install pinned `aiohttp==3.14.3` using the
   deployment's trusted package source. Install the reviewed controller at
   `/opt/deytt-openflux/openflux_manager.py` (root-owned, mode0644).
3. Generate one random32-byte URL-safe bearer into a root-only mode0600 env
   file `/etc/deytt-openflux/controller.env` with `OPENFLUX_MANAGER_TOKEN`.
   Add this same value and `OPENFLUX_MANAGER_URL=https://DE_TLS_HOST/internal/openflux/v1`
   to the backend's private service environment. Do not print or commit either.
4. Review/install `openflux-manager.service`, run `systemd-analyze verify`, then
   `daemon-reload`. The defaults are two workers, aggregate512MiB hard memory,
   384MiB high watermark,80% CPU,96 tasks,1024 FDs, worker GOMEMLIMIT160MiB.
   This is an initial cap for the1vCPU/2GiB DE host, not a measured load claim.
5. Include the exact nginx TLS location snippet; check `nginx -t`, then reload.
   The private listener must remain loopback. No firewall/Xray/Hysteria changes.
6. Pull reviewed backend source into `/home/deploy/site-connect-delivery` on `main`.
   Run `tools/deploy-miniapp-backend.sh --openflux --check`, then
   `tools/deploy-miniapp-backend.sh --openflux`. This explicit scope compares
   the four changed application files against the audited starting commit
   `1bfa562e796b3a47cefe0c34219c1ff44ed28d63`, refuses any other runtime bytes,
   saves exact rollback copies, installs local Git bytes into the unversioned
   `/opt/deytt-core` runtime and restarts only `vpn-admin`. The ordinary
   Mini App mode retains its original fixed baseline and behavior. If any
   runtime file has drifted, stop and reconcile it explicitly; never bypass
   the guard. Missing env keeps OpenFlux disabled by default.
7. Verify unauthorized internal request401 without room creation; authorized
   listing is empty. Then request the optional profile from the real app; never
   put its response or headers into logs. Confirm app slot claimed only after
   worker readiness, distinct resources on a second authorized installation,
   cap rejection, renewal, logout kill and expiry. Inspect worker RSS/FD/thread
   counts and existing VPN health before expanding beyond two.
8. Root must demonstrate a fresh website through selected OpenFlux on the
   connected phone with actual VPN ownership/carrier traffic before any release.

Rollback: unset both backend OpenFlux env values and restart affected backend;
stop controller (kills all child workers), remove its nginx include, validate
nginx and reload. Normal subscription generation and prior routes remain intact.
Private profile state contains PSKs and room capabilities: remove only after
controller is stopped and after confirming the exact private state directory.

## Local checks

Run targeted `pytest` for `test_openflux.py`, `test_openflux_manager.py`, existing
`test_app_device_slot.py` and Telegram session revocation tests. Controller
process/HTTP tests use fake workers and synthetic room UUIDs, never remote room
creation. Syntax/diff checks do not replace production process or phone acceptance.
