# Edge Node Deployment

Portable edge-node provisioning lives in [`edge-node/`](../edge-node/README.md). Supported edge hosts are **Ubuntu 22.04/24.04** and **Debian 12** with systemd, Docker Compose v2, public IPv4, and verified SSH access.

## Protocols & Ports

| Protocol | Port | Termination |
|---|---:|---|
| VLESS XHTTP / WS & Trojan WS over TLS | TCP `443` | Nginx container → Xray container |
| VLESS Reality/XHTTP RU-to-edge bridge | TCP `8443` | Xray container (when enabled centrally) |
| Hysteria 2 (Apple / Google / Yandex masquerade) | UDP `8443`, `8445`, `8447` | Hysteria containers |
| `l3ap/2` direct tunnel (optional, `edge-node/l3ap/`) | TCP/UDP `18443` (+ hop ports) | `l3ap-server` host service |
| ACME HTTP-01 & HTTPS redirect | TCP `80` | Host Nginx / Certbot |

Central subscription generation in `vpn-admin` builds the Happ feed in fixed order (`auto-select` → `personal LTE` → `DE, FI, US, CA, PL, IT, RU`), adding each registered region from `EDGE_NODES_JSON`. User UUIDs are replicated by `sync_xray_clients.py` + `xray_config_guard.py` (`mode: "docker"` in `XRAY_REPLICAS_JSON` validates candidate configs in a temporary container and applies hot credential deltas over the Unix API socket or restarts the `xray` service cleanly).

## DNS & Provisioning

1. Create a Cloudflare `A` record for the edge domain (e.g. `fl.deytt.space`) with **DNS only** (gray cloud) — Cloudflare HTTP proxy does not carry Hysteria UDP. Add `AAAA` only if IPv6 is configured and verified on the host.
2. Open TCP `80`, `443`, `8443`, SSH (`22` or custom admin port), and UDP `8443`, `8445`, `8447` in both provider and host firewalls.
3. Verify the target SSH host key fingerprint and add it to `known_hosts` beforehand (unknown host keys are never auto-accepted).
4. Run `edge-node/scripts/provision-and-register.sh --mode docker` from the central server (see [../edge-node/README.md](../edge-node/README.md)). Optionally set `EDGE_TROJAN_DOMAIN` if Trojan uses a separate hostname.
5. Verify `/api/hysteria-auth` reachability from the edge, inspect the authenticated `/sub/token/{token}` feed, and verify every published profile through a real client + external HTTPS canary.

## AmneziaWG on Edge Hosts

Docker edge provisioning does **not** manage AmneziaWG. To expose AWG 1.5 / 3.1 from an edge VPS, install the `amneziawg` host kernel module and interfaces separately, place AWG forwarding/NAT rules before Docker `FORWARD DROP` chains, and add the verified contour to `AWG15_SERVERS_JSON` / `AWG31_SERVERS_JSON` (see [03-amneziawg.md](03-amneziawg.md)).

## Verification

```bash
cd /opt/deytt-edge
docker compose --env-file .env -f docker-compose.yml ps
sudo /opt/deytt-edge/reload-docker.sh --verify-only
```

## Same-Node Google IPv6 Egress (Gemini / AI Studio)

`tools/direct_google_ipv6.py` prepares isolated `0600` Xray/Hysteria candidates without mutating live configs (`xray --input ... --output ...` / `hysteria --input ... --output ...`). It uses `gemini-direct-ipv6` (`domainStrategy=UseIPv6`) in Xray and `gemini_direct_ipv6` (`direct` mode `6`) in Hysteria for 16 Google domain families (including `google.com`, `googleapis.com`, `gstatic.com`, `googleusercontent.com`, `ggpht.com`, `google.dev`, `g.co`, `recaptcha.net`).

- Validate candidates with native `xray run -test` / isolated Hysteria smoke check and verify authenticated Gemini over each affected VPN profile on nodes with working IPv6.
- Synchronization strips central managed Google bundles before target validation and restores each target's own validated bundle in place; unconfigured nodes do not inherit another node's bundle.
- Legacy DE-hop selective egress (`tools/selective_google_egress.py` via `127.0.0.1:10869` / `gemini-de-egress`) is retained only for compatibility with existing managed bundles.
