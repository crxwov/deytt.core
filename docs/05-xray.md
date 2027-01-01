# Xray (VLESS, Trojan, AnyTLS, l3ap/2 & Cascades)

Xray (`xray` 26.11.9 verified across the fleet) is active across the central and regional edge nodes, serving **VLESS** (XHTTP, WS rollback, Reality), **Trojan** (WS / TCP relay), **Personal LTE** (XHTTP over CDN), and **AnyTLS** (direct endpoints for `deytt./connect`). Direct **l3ap/2** routes are injected alongside them for `./connect` clients.

## Subscription & Routing Invariants

Happ feeds (`/sub/token/{token}`) enforce a strict order (`app/_protocols/connections/happ.py` and `verify_happ_subscription.py`):

1. `auto-select`
2. `personal LTE` (`app/personal_lte.py`)
3. Regional nodes in order: `DE`, `FI`, `US`, `CA`, `PL`, `IT`, `RU` — each providing `VLESS`, `Trojan`, and `Hysteria 2`.

Routing split:
- **`(stable)` foreign routes** (VLESS XHTTP/Reality, Trojan) traverse the **RU cascade** (`ru.deytt.space`) before reaching foreign exits.
- **`(speed)` routes** (Hysteria 2 and direct AnyTLS in `./connect`) dial native regional endpoints directly.
- RU-to-DE chain cards are never published in the Happ feed or included in `auto-select`.
- Every configured edge must provide a working Trojan outbound.

## Transports & Endpoints

- **VLESS XHTTP (`VLESS_XHTTP_PATH`, `VLESS_XHTTP_ROUTES`)**: Primary wrapped transport for Happ and `./connect`; per-region overrides (`auto`, `de`, `fi`, `us`, `ca`, `pl`, `it`, `ru`) are validated via Pydantic `VlessXhttpRoute`. Uses `packet-up` / `auto` modes (avoid `stream-up` / `stream-one` on current cascades).
- **VLESS Reality & TCP+TLS (`auto_pick_transport`)**: Loopback Xray listener (`9444` / `9443`) fronted by Nginx `stream` on port `443` (`server-configs/nginx/stream-auto-pick.conf`, `ru-regional-443-map.conf`).
- **Trojan (`TROJAN_INTERNAL_PORT`, `TROJAN_WS_PATH`)**: Terminated behind Nginx TLS (`20444`) or TCP relay where configured (e.g., FI standard-port relay).
- **Personal LTE (`app/personal_lte.py`)**: Dedicated XHTTP `packet-up` over `front.deytt.space:443` (`deytt-personal-lte.service`) with a `30 GB` monthly quota (`1 GB` trial), reset on the Asia/Yekaterinburg calendar month.
- **Direct AnyTLS (`app/personal_anytls.py`)**: Injects `route:<REGION>:ANYTLS` on port `18445` (`DE`, `FI`, `US`, `CA`, `PL`, `IT`, `RU`) into authenticated `deytt./connect` sing-box profiles when the node password env vars (`DEYTT_ANYTLS_*`) are set (`server-configs/systemd/deytt-anytls.service`).
- **Direct l3ap/2 (`app/personal_l3ap.py`)**: Injects `route:<REGION>:L3AP` (`FI`, `DE`, `RU`, `IT`, `PL`, `CA`) under `deytt.l3ap_routes` for `deytt./connect` clients when `DEYTT_L3AP_<REGION>_ADDR` and 64-hex `DEYTT_L3AP_<REGION>_PSK` are set in runtime env. Kept under `deytt.l3ap_routes` so Happ and older clients ignore it cleanly.

## Guarded Configuration & Hot Account Sync

`vpn-admin/app/scripts/sync_xray_clients.py` and `vpn-admin/app/scripts/xray_config_guard.py` manage Xray synchronization across host and Docker nodes (`XRAY_REPLICAS_JSON`):

- Deterministic client UUIDs derived from `VLESS_UUID_NAMESPACE` (`uuid5`).
- Candidate configs are staged with mode `0640` and validated as the effective service user/group (or Compose image user for Docker).
- On nodes bootstrapped with `--enable-hot` (`server-configs/systemd/xray.service.d/30-account-api.conf` or Compose tmpfs API socket), `xray_config_guard.py` diffs live VLESS/Trojan accounts and applies only the credential delta over the Unix API socket without restarting Xray or dropping unrelated streams.
- Listener/routing changes perform a guarded restart with a bounded health window and automatic rollback from root-only `.xray-backup-*.json` + `.meta` pairs.
- Read-only traffic stats are queried via the scoped `deytt-xray-stats` helper (`main` and `lte`).

## Verification

```bash
python3 -m app.scripts.verify_happ_subscription
python3 -m app.scripts.check_auto_pick_edges
python3 -m app.scripts.sync_xray_clients --dry-run
```
