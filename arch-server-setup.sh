#!/bin/bash
# ============================================================================
# Arch Linux Server Setup Script
# Запуск: sudo bash arch-server-setup.sh [hostname]
# ============================================================================
set -euo pipefail

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
log()  { echo -e "${GREEN}[✓]${NC} $1"; }
warn() { echo -e "${YELLOW}[!]${NC} $1"; }
info() { echo -e "${BLUE}[→]${NC} $1"; }
error(){ echo -e "${RED}[✗]${NC} $1"; exit 1; }

[[ $EUID -ne 0 ]] && error "Запустите от root: sudo bash $0"

USERNAME="${SUDO_USER:-deploy}"
HOSTNAME_NEW="${1:-archserver}"

echo ""
echo "=========================================="
echo "  Arch Linux Server Setup"
echo "  User: $USERNAME | Host: $HOSTNAME_NEW"
echo "=========================================="
echo ""

# 1. Обновление системы
info "Обновление системы..."
pacman -Syu --noconfirm
log "Система обновлена"

# 2. Базовые пакеты
info "Установка базовых пакетов..."
# Устанавливаем пакетами, игнорируя отсутствующие (--noconfirm уже есть)
pacman -S --needed --noconfirm \
    base-devel git vim nano htop tmux wget curl jq unzip tar rsync \
    net-tools iputils bind openssh cronie logrotate man-db sudo \
    which lsof strace tree bat fd ripgrep eza zoxide starship \
    reflector pacman-contrib \
    linux-headers dkms btrfs-progs dosfstools \
    smartmontools lm_sensors acpi powertop tlp \
    usbutils pciutils dmidecode ethtool iw \
    networkmanager nftables fail2ban audit \
    rng-tools haveged python python-pip nodejs npm go rustup \
    docker docker-compose podman buildah skopeo \
    fastfetch btop iotop iftop nload mtr tcpdump nmap \
    traceroute whois ldns ca-certificates gnupg openssl certbot \
    nginx caddy postgresql redis sqlite mariadb-clients \
    wireguard-tools openvpn \
    ffmpeg imagemagick ghostscript poppler || true

log "Базовые пакеты установлены (некоторые могли быть пропущены)"

# 3. Часовой пояс и NTP
info "Настройка времени..."
timedatectl set-timezone Asia/Yekaterinburg
systemctl enable --now systemd-timesyncd
timedatectl set-ntp true
log "TZ: Asia/Yekaterinburg, NTP on"

# 4. Hostname
info "Hostname: $HOSTNAME_NEW"
hostnamectl set-hostname "$HOSTNAME_NEW"
sed -i "s/^127\.0\.1\.1.*/127.0.1.1\t$HOSTNAME_NEW/" /etc/hosts 2>/dev/null || \
    echo -e "127.0.1.1\t$HOSTNAME_NEW" >> /etc/hosts
log "Hostname установлен"

# 5. Locale
info "Настройка локали..."
sed -i 's/#en_US.UTF-8 UTF-8/en_US.UTF-8 UTF-8/' /etc/locale.gen
sed -i 's/#ru_RU.UTF-8 UTF-8/ru_RU.UTF-8 UTF-8/' /etc/locale.gen
locale-gen
echo "LANG=en_US.UTF-8" > /etc/locale.conf
log "Локали: en_US.UTF-8, ru_RU.UTF-8"

# 6. SSH hardening
info "Настройка SSH..."
mkdir -p /etc/ssh/sshd_config.d
cat > /etc/ssh/sshd_config.d/hardened.conf << 'EOF'
PermitRootLogin no
PasswordAuthentication no
PubkeyAuthentication yes
MaxAuthTries 3
ClientAliveInterval 300
ClientAliveCountMax 2
X11Forwarding no
AllowTcpForwarding yes
GatewayPorts no
PermitTunnel no
LogLevel VERBOSE
EOF

cat > /etc/ssh/banner << 'EOF'
╔══════════════════════════════════════╗
║   Authorized access only!          ║
║   All activity is monitored.       ║
╚══════════════════════════════════════╝
EOF

sed -i '/^#Banner/d' /etc/ssh/sshd_config
grep -q "^Banner " /etc/ssh/sshd_config || echo "Banner /etc/ssh/banner" >> /etc/ssh/sshd_config

systemctl restart sshd
log "SSH hardened"

# 7. Firewall (nftables)
info "Настройка nftables..."
cat > /etc/nftables.conf << 'EOF'
#!/usr/sbin/nft -f
flush ruleset

table inet filter {
    chain input {
        type filter hook input priority 0; policy drop;
        iif lo accept
        ct state established,related accept
        ip protocol icmp accept
        ip6 nexthdr icmpv6 accept
        tcp dport 22 accept
        tcp dport { 80, 443 } accept
        ct state invalid drop
        counter log prefix "[nft] DROP: " drop
    }
    chain forward { type filter hook forward priority 0; policy drop; }
    chain output  { type filter hook output priority 0; policy accept; }
}
EOF
systemctl enable --now nftables
log "nftables enabled"

# 8. Fail2ban
info "Настройка fail2ban..."
cat > /etc/fail2ban/jail.local << 'EOF'
[DEFAULT]
bantime = 3600
findtime = 600
maxretry = 3
backend = systemd

[sshd]
enabled = true
port = ssh
filter = sshd
maxretry = 3
bantime = 7200
EOF
systemctl enable --now fail2ban
log "fail2ban enabled"

# 9. Сервисы
info "Включение сервисов..."
systemctl enable --now cronie
systemctl enable --now NetworkManager
systemctl enable --now reflector.timer 2>/dev/null || true
systemctl enable --now fstrim.timer
log "Сервисы включены"

# 10. Reflector
info "Обновление зеркал pacman..."
reflector --country Russia --protocol https --sort rate --save /etc/pacman.d/mirrorlist 2>/dev/null || \
    warn "Reflector не смог обновить зеркала (не критично)"
log "Зеркала обновлены"

# 11. Пользователь
info "Настройка пользователя $USERNAME..."
if id "$USERNAME" &>/dev/null; then
    usermod -aG wheel "$USERNAME"
else
    warn "Пользователь $USERNAME не найден, создаём..."
    useradd -m -G wheel -s /bin/bash "$USERNAME"
fi
mkdir -p "/home/$USERNAME/.ssh"
chmod 700 "/home/$USERNAME/.ssh"
chown "$USERNAME:$USERNAME" "/home/$USERNAME/.ssh"
log "Пользователь $USERNAME готов"

# 12. Sudo
info "Настройка sudo..."
grep -q "^%wheel ALL=(ALL:ALL) ALL" /etc/sudoers || \
    echo "%wheel ALL=(ALL:ALL) ALL" >> /etc/sudoers
log "sudo для wheel настроен"

# 13. Docker
info "Настройка Docker..."
usermod -aG docker "$USERNAME" 2>/dev/null || true
systemctl enable --now docker
log "Docker enabled"

# Финал
echo ""
echo "=========================================="
echo "  ✅ Настройка завершена!"
echo "=========================================="
echo "  Host:     $HOSTNAME_NEW"
echo "  User:     $USERNAME"
echo "  TZ:       Asia/Yekaterinburg"
echo "  Firewall: nftables ON"
echo "  Fail2ban: ON"
echo "  Docker:   ON"
echo "  SSH:      hardened"
echo ""
echo "  Перезагрузите: sudo reboot"
echo "=========================================="