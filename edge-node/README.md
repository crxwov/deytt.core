# Portable Edge Node (`edge-node/`)

Docker Compose (and native fallback) installer that deploys a Happ / `deytt./connect` edge node (Nginx + Xray + Hysteria 2 + Certbot + optional `openflux-manager`) and registers it in `vpn-admin`.

**Supported OS:** Ubuntu 22.04/24.04 and Debian 12 with systemd, public IPv4, and Docker Compose v2.

## Exposed Ports

| Traffic | Port | Termination |
|---|---:|---|
| HTTPS for VLESS XHTTP/WS & Trojan WS | TCP `443` | Nginx container → Xray container |
| VLESS Reality/XHTTP RU-to-edge bridge | TCP `8443` | Xray container (when centrally enabled) |
| Hysteria 2 (`apple`, `google`, `yandex` masquerade) | UDP `8443`, `8445`, `8447` | Hysteria containers |
| `l3ap/2` direct tunnel (optional) | TCP/UDP `18443` (+ hop ports) | `l3ap-server` host service |
| HTTPS redirect & ACME HTTP-01 | TCP `80` | Host Nginx / Certbot |

## DNS & Firewall Prerequisites

1. Point an `A` record (e.g. `fl.deytt.space`) to the edge public IPv4 in Cloudflare with **DNS only** (gray cloud) so Hysteria UDP is not blocked by Cloudflare's HTTP proxy. Add `AAAA` only if IPv6 is configured and verified on the host.
2. Allow TCP `22` (or the configured SSH port), `80`, `443`, `8443`, and UDP `8443`, `8445`, `8447` in both provider and host firewalls.
3. Verify the edge SSH host key fingerprint and add it to `known_hosts` before running the installer.

## Provision & Register

Run from the central server checkout with a valid SSH key, known host key, and `vpn-admin` runtime environment:

```bash
sudo ./edge-node/scripts/provision-and-register.sh \
  --label '🇫🇮' \
  --domain fl.deytt.space \
  --edge-host fl.deytt.space \
  --auth-url https://deytt.space/api/hysteria-auth \
  --ssh-key /path/to/edge-ssh-key \
  --env-file /path/to/live/vpn-admin/.env \
  --python /path/to/vpn-admin-python \
  --ssh-port 22 \
  --mode docker
```

- Optional `EDGE_TROJAN_DOMAIN`: set when Trojan uses a separate hostname on the edge; the installer checks DNS, issues/expands the certificate to cover both names, and renders Nginx accordingly.
- Pass `--mode native` (or `--xray-mode native|docker` in `register_edge_node.py`) for existing host-native edge setups.
- Optional `l3ap/2` edge install: run `sudo ./edge-node/l3ap/install-l3ap.sh --binary <path> --sni <domain> --cert <fullchain> --key <privkey> --tcp-port 18443 --udp-port 18443 --hop-ports <ports>` to install/update `l3ap-server` idempotently.
- AmneziaWG is **not** part of the Docker stack; host kernel modules and AWG interfaces (`awg0`/`awg3`) must be provisioned separately and registered in `AWG15_SERVERS_JSON` / `AWG31_SERVERS_JSON`.

## Operations & Verification

```bash
cd /opt/deytt-edge
docker compose --env-file .env -f docker-compose.yml ps
sudo /opt/deytt-edge/reload-docker.sh --verify-only
```

- Runtime Xray config: `/usr/local/etc/xray/config.json` (central sync via `sync_xray_clients.py` + `xray_config_guard.py` creates `.xray-backup-*` / `.sync-backup` files before replacement).
- Edge stack directory: `/opt/deytt-edge`; certificates: `/etc/letsencrypt`.
- Always verify updated `/sub/token/{token}` feeds and real HTTPS traffic through every published protocol after registration.
