#!/usr/bin/env bash
set -euo pipefail

# Idempotent installer for l3ap-server on an edge node.
# Usage:
#   sudo ./install-l3ap.sh \
#     --binary /path/to/l3ap-server-linux-amd64 \
#     --sni fl.deytt.space \
#     --cert /etc/letsencrypt/live/fl.deytt.space/fullchain.pem \
#     --key /etc/letsencrypt/live/fl.deytt.space/privkey.pem \
#     --tcp-port 18443 \
#     --udp-port 18443 \
#     --hop-ports 18450,18451,18452,18453 \
#     [--tunnel-path /api/v1/sync] \
#     [--decoy-url https://deytt.space] \
#     [--psk-file /etc/l3ap/psk.hex]

BINARY=""
SNI=""
CERT=""
KEY=""
TCP_PORT=""
UDP_PORT=""
HOP_PORTS=""
TUNNEL_PATH="/api/v1/sync"
DECOY_URL="https://deytt.space"
PSK_FILE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --binary) BINARY="$2"; shift 2 ;;
    --sni) SNI="$2"; shift 2 ;;
    --cert) CERT="$2"; shift 2 ;;
    --key) KEY="$2"; shift 2 ;;
    --tcp-port) TCP_PORT="$2"; shift 2 ;;
    --udp-port) UDP_PORT="$2"; shift 2 ;;
    --hop-ports) HOP_PORTS="$2"; shift 2 ;;
    --tunnel-path) TUNNEL_PATH="$2"; shift 2 ;;
    --decoy-url) DECOY_URL="$2"; shift 2 ;;
    --psk-file) PSK_FILE="$2"; shift 2 ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

for req in BINARY SNI CERT KEY TCP_PORT UDP_PORT; do
  if [[ -z "${!req}" ]]; then
    echo "Missing required option for $req" >&2
    exit 2
  fi
done

if [[ ! -f "$BINARY" ]]; then
  echo "Binary not found: $BINARY" >&2
  exit 1
fi
if [[ ! -r "$CERT" || ! -r "$KEY" ]]; then
  echo "Cert or key missing/unreadable: $CERT / $KEY" >&2
  exit 1
fi

id -u l3ap >/dev/null 2>&1 || useradd --system --home /nonexistent --shell /usr/sbin/nologin l3ap
install -d -m 0755 /opt/l3ap
install -d -m 0750 -o root -g l3ap /etc/l3ap

install -m 0755 "$BINARY" /opt/l3ap/l3ap-server.new
mv -f /opt/l3ap/l3ap-server.new /opt/l3ap/l3ap-server

# Copy cert/key into /etc/l3ap/tls so the unprivileged l3ap user can read them
# without changing permissions on /etc/letsencrypt/archive.
install -d -m 0750 -o root -g l3ap /etc/l3ap/tls
install -m 0640 -o root -g l3ap "$CERT" /etc/l3ap/tls/fullchain.pem
install -m 0640 -o root -g l3ap "$KEY" /etc/l3ap/tls/privkey.pem

PSK=""
if [[ -n "$PSK_FILE" && -f "$PSK_FILE" ]]; then
  PSK="$(tr -d '[:space:]' < "$PSK_FILE")"
elif [[ -f /etc/l3ap/config.json ]]; then
  PSK="$(python3 -c 'import json; print(json.load(open("/etc/l3ap/config.json")).get("psk_hex",""))' 2>/dev/null || true)"
fi
if [[ ! "$PSK" =~ ^[0-9a-fA-F]{64}$ ]]; then
  PSK="$(openssl rand -hex 32)"
fi

python3 - "$TCP_PORT" "$HOP_PORTS" "$TUNNEL_PATH" "$DECOY_URL" "$PSK" <<'PY'
import json, os, sys
port_str, hop_csv, tunnel_path, decoy_url, psk = sys.argv[1:6]
hop_ports = [int(p.strip()) for p in hop_csv.split(",") if p.strip()]
cfg = {
    "listen_host": "0.0.0.0",
    "listen_port": int(port_str),
    "tunnel_path": tunnel_path,
    "psk_hex": psk.lower(),
    "cert_path": "/etc/l3ap/tls/fullchain.pem",
    "key_path": "/etc/l3ap/tls/privkey.pem",
    "decoy_upstream": decoy_url,
    "allow_any_lane": False,
    "shape_streams": True,
    "hop_ports": hop_ports,
}
tmp = "/etc/l3ap/config.json.tmp"
with open(tmp, "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, indent=2)
    fh.write("\n")
os.chmod(tmp, 0o640)
os.replace(tmp, "/etc/l3ap/config.json")
PY
chown root:l3ap /etc/l3ap/config.json
chmod 0640 /etc/l3ap/config.json

# Keep TLS copy refreshed on certbot renewals when certbot hooks exist.
if [[ -d /etc/letsencrypt/renewal-hooks/deploy ]]; then
  cat >/etc/letsencrypt/renewal-hooks/deploy/l3ap-tls-sync.sh <<HOOK
#!/usr/bin/env bash
set -euo pipefail
if [[ -d /etc/l3ap/tls && -f "$CERT" && -f "$KEY" ]]; then
  install -m 0640 -o root -g l3ap "$CERT" /etc/l3ap/tls/fullchain.pem
  install -m 0640 -o root -g l3ap "$KEY" /etc/l3ap/tls/privkey.pem
  systemctl restart l3ap-server.service || true
fi
HOOK
  chmod 0755 /etc/letsencrypt/renewal-hooks/deploy/l3ap-tls-sync.sh
fi

cat >/etc/systemd/system/l3ap-server.service <<'UNIT'
[Unit]
Description=l3ap/2 Go server (h3 + h2 + split + decoy)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=l3ap
Group=l3ap
WorkingDirectory=/opt/l3ap
ExecStart=/opt/l3ap/l3ap-server server --config /etc/l3ap/config.json
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadOnlyPaths=/etc/l3ap /opt/l3ap
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
UNIT

if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow "${TCP_PORT}/tcp" comment 'l3ap TCP' >/dev/null
  ufw allow "${UDP_PORT}/udp" comment 'l3ap UDP' >/dev/null
  if [[ -n "$HOP_PORTS" ]]; then
    IFS=',' read -r -a HOPS <<< "$HOP_PORTS"
    for p in "${HOPS[@]}"; do
      p="$(echo "$p" | tr -d '[:space:]')"
      [[ -n "$p" ]] && ufw allow "${p}/udp" comment 'l3ap UDP hop' >/dev/null
    done
  fi
fi

systemctl daemon-reload
systemctl enable l3ap-server.service >/dev/null
systemctl restart l3ap-server.service
systemctl is-active --quiet l3ap-server.service
echo "L3AP_DEPLOYED sni=${SNI} tcp=${TCP_PORT} udp=${UDP_PORT} hops=${HOP_PORTS}"
