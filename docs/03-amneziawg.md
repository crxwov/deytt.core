# AmneziaWG (`awg0` / `awg3`)

The customer-facing flow supports exactly two canonical AmneziaWG versions (no aggressive/light presets and no AWG 2.0):

- **AmneziaWG 1.5** — one `wireguard` client per provisioned contour in `AWG15_SERVERS_JSON` (default `awg0`, UDP/51820, subnet `10.8.0.0/24`, canonical params `Jc=4`, `Jmin=40`, `Jmax=70`, `S1=17`, `S2=11`, `I1=3`, `MTU=1280`).
- **AmneziaWG 3.1** — one `wireguard31` client per provisioned server in `AWG31_SERVERS_JSON` (default `awg3`, UDP/51823, subnet `10.8.3.0/24`, requiring `S1..S4 >= 12`, 32-byte `HeaderProtectionKey`, `RandomTrailers`, `DisableCookies`).

## Server Catalogs

`AWG15_SERVERS_JSON` and `AWG31_SERVERS_JSON` share the same JSON schema. Each entry must point to a real provisioned contour with its own endpoint, interface, config path, and subnet; countries appear on `/amnezia/token/{token}` only when explicitly configured.

For remote contours, entries additionally specify `ssh_host`, `ssh_port`, `ssh_user`, `ssh_key`, and `known_hosts`. Remote peer commands run over SSH with `StrictHostKeyChecking=yes` (distinguishing identical UDP ports by `(host, port)`).

Example entry (`AWG15_SERVERS_JSON`):

```json
[{
  "id": "nl",
  "short_label": "NL",
  "label": "Нидерланды",
  "host": "awg.deytt.space",
  "port": 51820,
  "interface": "awg0",
  "conf": "/etc/amnezia/amneziawg/awg0.conf",
  "subnet_base": "10.8.0."
}]
```

Legacy interfaces `awg1` (`51821`, `10.8.1.`) and `awg2` (`51822`, `10.8.2.`) are retained only for revoking/migrating historical records and are never issued for new clients.

## Key Lifecycle & Web Delivery

- **Generation**: `uebot` idempotently creates one client per `AWG15_SERVERS_JSON` and `AWG31_SERVERS_JSON` entry, adds peers to the corresponding server contours, and rolls back created records/peers on partial failure.
- **Web import page (`/amnezia/token/{token}`)**: Renders per-server cards (`<SHORT> · deytt./custom`), `vpn://` import strings for Amnezia VPN, and optional raw `.conf` downloads (`ALLOW_RAW_CONFIG_DOWNLOAD`).
- **Native subscription API (`/sub/token/{token}`)**: `?format=amneziawg` and `?format=amneziawg31` (with optional `&server_id=`) return `.conf` payloads and `X-Deytt-Awg-Servers` manifests for `deytt./connect`.
- **Monthly quota (`awg_plans`)**: Account-wide monthly byte quota tracked via delta counters in `client_traffic_counters` (`source_id LIKE 'awg:%'`), so key resets cannot clear accumulated usage. Exceeding quota or expiry revokes peers across active contours.

## Synchronization (`sync_awg.py`)

`sync_awg.py` synchronizes active PostgreSQL peers with `/etc/amnezia/amneziawg/awg0.conf` (`10.8.0.`) and `/etc/amnezia/amneziawg/awg3.conf` (`10.8.3.`):

- Acquires a file lock (`sync_awg.lock`) to prevent concurrent runs.
- Validates WireGuard public keys (`WG_PUBKEY_RE`), IPv4 addresses, and uniqueness across active peers (`ensure_unique_clients`).
- Backs up existing configs, preserves `[Interface]` blocks, atomically rewrites configs, applies via `awg syncconf`, and rolls back on failure.

## Verification & Migration

```bash
sudo awg show awg0
sudo awg show awg3
sudo systemctl is-active awg-quick@awg0.service awg-quick@awg3.service
python3 tools/check_awg_catalog.py
```

Note that Docker-based Happ edge migrations do not migrate AmneziaWG: AWG requires the host kernel module (`amneziawg`), host interfaces, UDP firewall rules, forwarding, and NAT rules placed before Docker `FORWARD DROP` chains. Local service accounts writing configs atomically via `os.replace` require directory write permissions (e.g. `0770`, never world-writable).
