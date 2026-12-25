# Hysteria 2

**Units:** `hysteria-server@<profile>.service` (host) / `hysteria` container (Docker edge)  
**Configs:** `/etc/hysteria/config-<profile>.yaml` | **Templates:** `server-configs/hysteria/`

## Primary Profiles & Multi-Region Fleet

`vpn-admin` seeds four `hysteria2` profiles in `obfuscation_profiles` (`app/_database/migrations/profiles.py`):

| Profile | Port | Display Name | Masquerade SNI | TrafficStats |
|---|---:|---|---|---:|
| `apple_proxy` | 8443 | Apple Proxy | `www.apple.com` | `127.0.0.1:9999` |
| `microsoft_proxy` | 8444 | Microsoft Proxy | `www.microsoft.com` | `127.0.0.1:10000` |
| `google_proxy` | 8445 | Google Proxy | `www.google.com` | `127.0.0.1:10001` |
| `cloudflare_proxy` | 8446 | Cloudflare Proxy | `www.cloudflare.com` | `127.0.0.1:10002` |

All four standard database profiles use `masquerade_type: "proxy"` with `rewriteHost: true`.

In production Happ and `deytt./connect` feeds, `happ_hysteria_profile` selects the active profile (default `apple_proxy`), and Hysteria 2 (`(speed)`) connects directly over UDP to native regional endpoints configured via `HYSTERIA_ENDPOINT_HOST` and `EDGE_NODES_JSON` (`nl.deytt.space`, `de.deytt.space`, `fl.deytt.space`, `ru.deytt.space`, plus edge nodes such as IT). Edge nodes must use **DNS-only** (gray cloud) records because HTTP proxies do not forward Hysteria UDP.

### Port Hopping & Relays

- `HYSTERIA_PRIMARY_PORT_OVERRIDE` supports single ports (`"8443"`) or port-hopping ranges (`"8443,20000-50000"`); empty disables hopping.
- `server-configs/systemd/deytt-hysteria-porthop.service` (`deytt-hysteria-porthop.sh`), `server-configs/hysteria/udp_relay.py`, and `deytt-ru-hysteria-relay.service` / `deytt-fi-hysteria-relay.service` provide UDP port-hopping and relay units where configured.
- Optional `*_front_host` + `*_sni_host` overrides allow routing through a stateful UDP relay while keeping TLS SNI bound to the destination edge.
- `auto_pick` certificate copies are refreshed atomically by `server-configs/hysteria/deploy-auto-pick-certificate.sh` on certbot renewal.

## Authentication & Subscriptions

- **Edge auth endpoint**: `POST /api/hysteria-auth` (`vpn-admin/app/routers/hysteria_auth.py`) validates Hysteria client tokens/passwords centrally for edge nodes (`Hysteria` HTTP auth).
- **Happ / text URI format**: `hy2://{password}@{host}:{port}?sni={sni}...` (with optional Salamander `obfs` when `HYSTERIA_EDGE_OBFS_ENABLED=true` and optional `pinSHA256` from `HYSTERIA_CERT_PIN_SHA256`).
- **Sing-box JSON format**: Included alongside VLESS, Trojan, and AnyTLS in `/sub/token/{token}?format=singbox` (`app/_protocols/subscriptions/singbox.py`).

## Diagnostics

```bash
systemctl list-units 'hysteria-server@*.service'
journalctl -u hysteria-server@apple_proxy.service -n 50 --no-pager
curl -s http://127.0.0.1:9999/online
```
