# Security Hardening & Operations

This document summarizes active host, network, application, and configuration-rollout security controls.

> **Note on `server-hardening.sh`:** The legacy all-in-one `server-hardening.sh` script is intentionally disabled by an early error guard because it reflects older single-host assumptions. Apply scoped changes from `server-configs/` individually with backups and per-service verification.

---

## 1. Host & Network Hardening (`server-configs/`)

### Reverse Proxy & Service Isolation
- `vpn-admin` (`uvicorn`) binds strictly to `127.0.0.1:8000` (`server-configs/systemd/vpn-admin.service`).
- Nginx (`server-configs/nginx/nl-site.conf`) handles TLS termination, serves `public-site/dist/` directly, and proxies `/admin/` and backend endpoints to loopback. Validate with `nginx -t` and back up active site configs before reloading.
- `.env` files are owned by the service account with mode `0600` (or `0640` group-readable where required) and must never be committed.

### Firewall (`nftables` / `ufw`) & Kernel Tuning
- Core nodes use `nftables` (`server-configs/firewall/deytt-filter.nft`, default `drop` incoming) allowing only established/related, loopback, SSH (`22/tcp`), HTTP/HTTPS (`80, 443/tcp`), active Hysteria 2 UDP ports, active AmneziaWG UDP ports (`51820`, `51823`), MTProxy port (`2053/tcp`), and rate-limited ICMP.
- Edge nodes (Ubuntu/Debian, e.g., Italy in edge node UFW template) use UFW (`deny incoming`), `sshd-hardening.conf` (`PermitRootLogin prohibit-password`, key-only auth, non-default SSH port such as `22` with matching `ssh.socket`), and `fail2ban` (`bantime` 1–2h on SSH failures).
- Kernel sysctls (`server-configs/security/`): `nf_conntrack` module loaded before `systemd-sysctl` (`deytt-conntrack.modules.conf`) with sized `nf_conntrack_max` (`65536` baseline, `131072` on DE), BBR (`deytt-bbr.modules.conf` + `fq` qdisc), and tuned UDP buffers (`16 MiB` where applicable).

---

## 2. Application Security

### `vpn-admin` (`app/security.py`, `app/admin_mfa.py`)
- **Authentication & Rate Limiting**: `bcrypt` password verification (`ADMIN_PASSWORD` validated for >= 12 chars and character classes) + PostgreSQL-backed `LoginRateLimiter` (**5 failed attempts per 900s** per client IP, trusting forwarding headers only from loopback).
- **Mandatory TOTP MFA**: Encrypted with `ADMIN_MFA_ENCRYPTION_KEY` (Fernet) + hashed one-time recovery codes.
- **Sessions & Step-Up Auth**: `HttpOnly; Secure; SameSite=Strict` cookie, **30-minute idle timeout**, per-request DB session/role re-validation, and **5-minute step-up re-authentication** (`/admin/security/step-up`) before viewing keys/configs/exports/payments/telemetry or changing staff/DNS/services.
- **RBAC**: Server-side route allowlists for `owner`, `admin`, `support`, `network_operator`, and `observer`.
- **CSRF, Headers & Audit**: `X-CSRF-Token` enforced on mutating `/admin/api/*`; `POST`-only logout; `SecurityHeadersMiddleware` sets CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` on `/admin/*`/HTML, and masks `Server: nginx`; append-only `admin_audit_events` logs metadata without secrets or request bodies; OpenAPI/Swagger UI disabled.

### `uebot`
- Shared `RateLimitMiddleware` (`60` updates/minute per user across messages and callbacks), `GlobalErrorHandler`, required channel membership check before handlers, HTML escaping (`html.escape`) on user-supplied values, and masked token/hash logging.

### Guest Checkout & Account Auth (`vpn-admin/app/routers/tg/`)
- Guest Platega checkout generates random `secrets.randbelow` IDs (never deterministic from unverified email) and is rate-limited per IP.
- Email OTP verification locks rows transactionally and binds link codes to the requesting `tg_id`.
- `deytt./connect` subscription fetches require valid `X-TG-App-Token` + `X-HWID` + platform metadata and enforce per-category (`mobile`/`desktop`) slot isolation.

---

## 3. Guarded Xray Configuration Rollout

`vpn-admin/app/scripts/xray_config_guard.py` governs Xray config activation across host and Docker nodes (`sync_xray_clients.py` invokes it locally and pushes the same guard to remote edges):

- Stages candidate bytes in the live config directory with mode `0640` and validates with `xray run -test` as the effective service user/group (or Docker Compose image user/mounts), rejecting configs root can parse but the daemon cannot read.
- Uses a per-directory lock and atomic replacement. On `--enable-hot` nodes (`30-account-api.conf` drop-in or Docker tmpfs Unix socket, requiring Xray `26.11.9`+), applies only the VLESS/Trojan credential delta to the running process without dropping active streams; revoking a key blocks new connections immediately.
- Listener/routing updates perform a guarded restart with a bounded stability check and automatic rollback from `.xray-backup-*.json` + `.meta` pairs (`xray-client-sync.service.d/30-guard-budget.conf` gives sync a 240s systemd start budget).
- Read-only statistics use the scoped `deytt-xray-stats` sudo helper (`main` and `lte`).
