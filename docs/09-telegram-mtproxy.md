# Telegram MTProxy (`alexbers/mtprotoproxy`)

**Admin UI:** `/admin/tg-proxies` | **Code:** `vpn-admin/app/mtproxy/`, `vpn-admin/app/routers/tg_proxies/` | **Tests:** `vpn-admin/tests/test_mtproxy*.py`

Provides per-user MTProto proxy links (`tg://proxy?server=...&port=...&secret=...`) with per-key concurrency limits, byte quotas, expiry enforcement, and live Prometheus metrics.

## Engine Selection & Modes

`alexbers/mtprotoproxy` (pinned commit archive + verified SHA-256 in `vpn-admin/app/config.py`) is used because it supports:
- Multiple per-user secrets (`USERS = {name: secret_hex}`)
- Hot reload via `SIGUSR2` (`systemctl reload mtprotoproxy.service`) without dropping existing sessions
- Per-user limits (`USER_MAX_TCP_CONNS`, `USER_DATA_QUOTA`, `USER_EXPIRATIONS` in `DD/MM/YYYY` node-local date)
- Per-user Prometheus metrics on `127.0.0.1:<MTPROXY_METRICS_PORT>` (default `8383`), including `user_connects_curr`

Supported modes:
- **fake-TLS (`ee` + secret + hex(domain))**: Default and enforced when `TLS_DOMAIN` is configured on a node (`front.deytt.space` across all current nodes). Classic secrets are rejected on TLS-enabled nodes.
- **secure (`dd` + secret)** / **classic (`secret`)**: Only on nodes without `TLS_DOMAIN`.

## Architecture & Control Transport

```text
uebot (@deyttbot)                    vpn-admin (/admin/tg-proxies)
  │ "+ proxy N GB" / self-grant        │ manual key issue / revoke / sync
  ▼ POST /admin/api/internal/*         ▼
  └─────────────── X-Internal-Token ───► app.mtproxy (tg_proxies, proxy_plans)
                                           │ builds /etc/mtprotoproxy/config.py
                                           ▼
                       Runner: SSH (deytt-mtproxy, host-key pinned, forced command)
                            or Local (sudo -n helper on panel host)
                                           │ atomic replace + validate
                                           ▼
                       systemctl reload mtprotoproxy.service (SIGUSR2)
```

### Node Transport (`servers.mtproxy_transport`)
- `ssh`: Remote nodes via dedicated `deytt-mtproxy` account with pinned SSH host-key fingerprint and forced command restricting operations to `metrics` and `apply`.
- `local`: Panel host via root-owned helper (`server-configs/mtproxy/deytt-mtproxy-control`) invoked with `sudo -n`, similarly restricted to `metrics` and `apply`.

### Production Node Matrix

| Region | Host | Endpoint (`endpoint:port`) | TLS Domain | Transport |
|---|---|---|---|---|
| `nl` | `deytt.space` | `nl.deytt.space:2053` | `front.deytt.space` | `ssh` |
| `de` | `de.deytt.space` | `de.deytt.space:2053` | `front.deytt.space` | `local` |
| `ru` | `ru.deytt.space` | `ru.deytt.space:2053` | `front.deytt.space` | `ssh` |
| `fi` | `fl.deytt.space` | `fl.deytt.space:2053` | `front.deytt.space` | `ssh` |

All four active nodes use fake-TLS domain `front.deytt.space` on raw TCP port `2053` (MTProxy must not pass through HTTP reverse proxies or Nginx HTTP).

## Sharing Protection, Plans & Quotas

1. **Per-user unique 32-hex secret** (`tg<user_id>_xxxxxx`), revocable per key or per plan.
2. **`USER_MAX_TCP_CONNS`**: Limits concurrent TCP sessions per key (default `MTPROXY_DEFAULT_MAX_CONNS=32`).
3. **Background monitor (`MTPROXY_STATS_INTERVAL`, default `60s`)**: Collects live `curr_connects` and cumulative traffic via epoch checkpoints (`tg_proxy_counters`) so proxy restarts never double-count or lose historical consumption.
4. **Shared `proxy_plans`**: One customer plan covers one shared `quota_bytes` across all ready nodes (currently 4 keys per plan). `mtproxy.issue_plan` accumulates quota and expiry idempotently; `enforce_plans` revokes keys on `used >= quota` or expiry.
5. **AmneziaWG monthly quota (`awg_plans`)**: Tracks account-wide AWG traffic deltas in `client_traffic_counters` (`source_id LIKE 'awg:%'`) so resetting an AWG key does not reset quota usage; exceeding quota/expiry revokes peers across active contours.

## Internal API (`X-Internal-Token` = `MINIAPP_INTERNAL_TOKEN`)

- `POST /admin/api/internal/proxy-plans` (`{tg_id, quota_gb, months, note}`)
- `GET /admin/api/internal/proxy-plans/status?tg_id=...`
- `POST /admin/api/internal/awg-plans` (`{tg_id, months}`)
- `POST /admin/api/internal/user-plans/revoke`
- `GET /admin/api/internal/traffic-summary?tg_id=...`
