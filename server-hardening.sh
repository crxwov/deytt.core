#!/bin/bash
# ============================================================================
# server-hardening.sh — Скрипт безопасности для сервера deyttvpn
# Запуск: ssh -p "${SSH_PORT:-22}" "${SSH_USER}@${SERVER_HOST}" → sudo bash /tmp/server-hardening.sh
# ============================================================================
set -euo pipefail

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
log()  { echo -e "${GREEN}[✓]${NC} $1"; }
warn() { echo -e "${YELLOW}[!]${NC} $1"; }
error(){ echo -e "${RED}[✗]${NC} $1"; exit 1; }

[[ $EUID -ne 0 ]] && error "Запустите от root: sudo bash $0"

# This legacy all-in-one script contains obsolete topology assumptions and must
# never mutate a running installation. Apply the reviewed files under
# server-configs/ individually with a backup and service-specific validation.
error "Legacy hardening script disabled: use reviewed server-configs with a scoped rollout"

echo ""
echo "=========================================="
echo "  Server Hardening Script"
echo "  $(date '+%Y-%m-%d %H:%M:%S')"
echo "=========================================="
echo ""

# ============================================================================
# P0: Изменить binding vpn-admin на 127.0.0.1 (было 0.0.0.0)
# ============================================================================
echo "--- [P0] Changing vpn-admin binding to 127.0.0.1 ---"

mkdir -p /etc/systemd/system/vpn-admin.service.d
cat > /etc/systemd/system/vpn-admin.service.d/override.conf << 'EOF'
[Service]
ExecStart=
ExecStart=/opt/deyttvpn/venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000 --workers 2 --no-server-header
EOF

systemctl daemon-reload
systemctl restart vpn-admin
sleep 3

if systemctl is-active --quiet vpn-admin; then
    log "vpn-admin restarted with 127.0.0.1 binding"
else
    error "vpn-admin failed to restart!"
    journalctl -u vpn-admin --no-pager -n 10
fi

# Проверка что порт больше не открыт наружу
if ss -tlnp | grep -q "0.0.0.0:8000"; then
    warn "Port 8000 still bound to 0.0.0.0! Check override."
else
    log "Port 8000 correctly bound to 127.0.0.1 only"
fi

echo ""

# ============================================================================
# P0: Исправить права .env файлов
# ============================================================================
echo "--- [P0] Fixing .env file permissions ---"

# vpn-admin работает от пользователя vpnadmin (группа vpn)
# Поэтому .env должен быть читаем группой vpn: chgrp vpn + chmod 640
if [ -f /opt/deyttvpn/vpn-admin/.env ]; then
    chgrp vpn /opt/deyttvpn/vpn-admin/.env
    chmod 640 /opt/deyttvpn/vpn-admin/.env
    log "vpn-admin .env → 640 (group vpn readable)"
else
    warn "vpn-admin .env not found"
fi
chmod 600 /opt/deyttvpn/uebot/.env 2>/dev/null && log "uebot .env → 600" || warn "uebot .env not found"

echo ""

# ============================================================================
# P1: Настроить nftables firewall
# ============================================================================
echo "--- [P1] Configuring nftables firewall ---"

# Проверяем установлен ли nftables
if ! command -v nft &> /dev/null; then
    warn "nftables not installed, trying ufw..."
    if command -v ufw &> /dev/null; then
        ufw default deny incoming
        ufw default allow outgoing
        ufw allow 22/tcp comment 'SSH'
        ufw allow 80/tcp comment 'HTTP (Caddy)'
        ufw allow 443/tcp comment 'HTTPS (Caddy)'
        ufw allow 8443/udp comment 'Hysteria2'
        ufw allow 51820:51822/udp comment 'AmneziaWG'
        ufw --force enable
        log "ufw configured and enabled"
    else
        error "Neither nftables nor ufw available! Install one manually."
    fi
else
    # Бэкап текущих правил перед применением
    if [ -f /etc/nftables.conf ]; then
        cp /etc/nftables.conf /etc/nftables.conf.bak.$(date +%Y%m%d_%H%M%S)
        log "nftables backup created"
    fi
    
    cat > /etc/nftables.conf << 'NFTEOF'
#!/usr/sbin/nft -f
flush ruleset

table inet filter {
    chain input {
        type filter hook input priority 0; policy drop;
        
        # Loopback
        iif lo accept
        
        # Established connections
        ct state established,related accept
        
        # ICMP
        ip protocol icmp accept
        ip6 nexthdr icmpv6 accept
        
        # SSH (custom port)
        tcp dport 22 accept
        
        # HTTP/HTTPS (Caddy)
        tcp dport { 80, 443 } accept
        
        # Hysteria2 VPN (UDP) — multiple instances (порты 8443-8446)
        udp dport 8443-8446 accept
        
        # AmneziaWG VPN (UDP)
        udp dport 51820-51822 accept
        
        # Drop everything else with logging
        counter log prefix "[nft] DROP: " drop
    }
    
    chain forward {
        type filter hook forward priority 0; policy drop;
    }
    
    chain output {
        type filter hook output priority 0; policy accept;
    }
}
NFTEOF
    
    # Валидация синтаксиса перед применением
    if nft -c -f /etc/nftables.conf 2>/dev/null; then
        systemctl enable --now nftables
        log "nftables validated, configured and enabled"
    else
        error "nftables config validation failed! Restoring backup..."
        if [ -f /etc/nftables.conf.bak.* ]; then
            latest_backup=$(ls -t /etc/nftables.conf.bak.* | head -1)
            cp "$latest_backup" /etc/nftables.conf
            warn "Restored previous nftables config from $latest_backup"
        fi
    fi
fi

echo ""

# ============================================================================
# P1: SSH Hardening
# ============================================================================
echo "--- [P1] SSH Hardening ---"

mkdir -p /etc/ssh/sshd_config.d
cat > /etc/ssh/sshd_config.d/hardened.conf << 'SSHEOF'
# Disable password authentication (use keys only!)
PasswordAuthentication no

# Key-based auth only
PubkeyAuthentication yes

# Limit auth attempts
MaxAuthTries 3

# Keep-alive settings
ClientAliveInterval 300
ClientAliveCountMax 2

# Disable forwarding
X11Forwarding no
AllowTcpForwarding yes
GatewayPorts no
PermitTunnel no

# Logging
LogLevel VERBOSE

# Banner
Banner /etc/ssh/banner
SSHEOF

# Создаём banner
cat > /etc/ssh/banner << 'BANNEREOF'
╔══════════════════════════════════════╗
║   Authorized access only!          ║
║   All activity is monitored.       ║
╚══════════════════════════════════════╝
BANNEREOF

# На Ubuntu сервис называется ssh.service, на Debian — sshd.service
if systemctl list-units --type=service | grep -q 'ssh.service'; then
    systemctl restart ssh.service
    log "SSH hardened: ssh.service restarted (PasswordAuthentication=no)"
elif systemctl list-units --type=service | grep -q 'sshd.service'; then
    systemctl restart sshd.service
    log "SSH hardened: sshd.service restarted (PasswordAuthentication=no)"
else
    error "SSH service not found!"
fi

echo ""

# ============================================================================
# P1: Fail2ban
# ============================================================================
echo "--- [P1] Configuring fail2ban ---"

if ! command -v fail2ban-client &> /dev/null; then
    warn "fail2ban not installed, installing..."
    apt update && apt install -y fail2ban 2>/dev/null || pacman -S --noconfirm fail2ban 2>/dev/null || true
fi

if command -v fail2ban-client &> /dev/null; then
    cat > /etc/fail2ban/jail.local << 'F2BEOF'
[DEFAULT]
bantime = 3600
findtime = 600
maxretry = 3
backend = systemd

[sshd]
enabled = true
port = 22
filter = sshd
maxretry = 3
bantime = 7200
F2BEOF
    
    systemctl enable --now fail2ban
    sleep 2
    
    if systemctl is-active --quiet fail2ban; then
        log "fail2ban enabled (SSH port 22)"
    else
        warn "fail2ban failed to start"
    fi
else
    error "fail2ban installation failed"
fi

echo ""

# ============================================================================
# P0: Заменить nginx на Caddy как reverse proxy
# ============================================================================
echo "--- [P0] Replacing nginx with Caddy ---"

# Останавливаем nginx если он занимает порт 443
if systemctl is-active --quiet nginx 2>/dev/null; then
    systemctl stop nginx
    systemctl disable nginx
    log "nginx stopped and disabled (freed port 443)"
fi

if ! command -v caddy &> /dev/null; then
    warn "Caddy not installed, installing..."
    apt update && apt install -y caddy 2>/dev/null || true
fi

if command -v caddy &> /dev/null; then
    cat > /etc/caddy/Caddyfile << 'CADDYEOF'
deyttrealy.duckdns.org {
    handle_path /admin/* {
        reverse_proxy localhost:8000
    }
    handle /sub/* {
        reverse_proxy localhost:8000
    }
    handle /health {
        reverse_proxy localhost:8000
    }
    handle /static/* {
        root * /opt/deyttvpn/vpn-admin
        file_server
    }
    redir / /admin/ 302
    encode gzip
}
CADDYEOF
    
    systemctl enable --now caddy
    sleep 2
    
    if systemctl is-active --quiet caddy; then
        log "Caddy configured and running on ports 80/443"
    else
        error "Caddy failed to start!"
        journalctl -u caddy --no-pager -n 10
    fi
else
    error "Caddy installation failed"
fi

echo ""

# ============================================================================
# Финальная проверка
# ============================================================================
echo "=========================================="
echo "  Final Status Check"
echo "=========================================="
echo ""

echo "Services:"
echo "  vpn-admin:  $(systemctl is-active vpn-admin)"
echo "  uebot:      $(systemctl is-active uebot)"
echo "  caddy:      $(systemctl is-active caddy 2>/dev/null || echo 'not installed')"
echo "  fail2ban:   $(systemctl is-active fail2ban 2>/dev/null || echo 'not installed')"
echo "  nftables:   $(systemctl is-active nftables 2>/dev/null || echo 'not available')"
echo ""

echo "Open ports:"
ss -tlnp | grep LISTEN | awk '{print "  " $4}' | sort -u
echo ""

echo "VPN Admin binding:"
ss -tlnp | grep 8000 | awk '{print "  " $4}'
echo ""

echo ".env permissions:"
ls -la /opt/deyttvpn/vpn-admin/.env 2>/dev/null | awk '{print "  vpn-admin: " $1}'
ls -la /opt/deyttvpn/uebot/.env 2>/dev/null | awk '{print "  uebot:     " $1}'
echo ""

echo "=========================================="
echo "  ✅ Hardening complete!"
echo "=========================================="
echo ""
echo "⚠️  ВАЖНО: После применения:"
echo "  1. Админка доступна ТОЛЬКО через https://deyttrealy.duckdns.org/admin/"
echo "  2. Порт 8000 закрыт для внешнего доступа"
echo "  3. SSH принимает только ключи (пароли отключены)"
echo "  4. Firewall блокирует все порты кроме: 22, 80, 443, 8443/udp, 51820-51822/udp"
echo ""
