#!/bin/bash
# ==============================================================================
# deploy-antiddos-fleet.sh — DEYTT Fleet Anti-DDoS Deployment & Triage Automation
# Usage:
#   bash tools/deploy-antiddos-fleet.sh --check <ssh-host>
#   bash tools/deploy-antiddos-fleet.sh --apply <ssh-host>
#   bash tools/deploy-antiddos-fleet.sh --rollback <ssh-host> <backup-dir>
#   bash tools/deploy-antiddos-fleet.sh --all-check
# ==============================================================================
set -euo pipefail

MODE="${1:-}"
TARGET_HOST="${2:-}"

KNOWN_HOSTS=("node-1" "node-2" "node-3")

function usage() {
    echo "Usage: $0 {--check <host> | --apply <host> | --rollback <host> <dir> | --all-check}"
    exit 1
}

function check_host() {
    local host="$1"
    echo "================================================================"
    echo " [AUDIT] Checking node: $host"
    echo "================================================================"
    ssh -o BatchMode=yes -o ConnectTimeout=5 "$host" "
        echo '--- System & Memory ---'
        uname -r
        free -m | awk 'NR==2{printf \"Memory: %dMB total, %dMB available\n\", \$2, \$7}'
        echo '--- TCP & Conntrack Sysctl ---'
        sudo sysctl net.ipv4.tcp_syncookies \
                    net.ipv4.tcp_max_syn_backlog \
                    net.netfilter.nf_conntrack_max \
                    net.netfilter.nf_conntrack_count 2>/dev/null || true
        echo '--- Fail2ban ---'
        sudo fail2ban-client status 2>/dev/null | grep 'Jail list' || echo 'Fail2ban: inactive/not installed'
        echo '--- Active Firewall Tables ---'
        sudo nft list tables 2>/dev/null || true
    " || {
        echo "FAILED: Unable to connect or execute audit on $host"
        return 1
    }
}

function apply_host() {
    local host="$1"
    echo "================================================================"
    echo " [APPLY] Hardening node: $host"
    echo "================================================================"

    # 1. Connectivity & Pre-check
    echo "[1/6] Verifying SSH and sudo..."
    ssh -o BatchMode=yes -o ConnectTimeout=5 "$host" "sudo -n true" || {
        echo "ERROR: Passwordless sudo or SSH failed on $host. Aborting."
        exit 1
    }

    # 2. Remote Timestamped Backup
    echo "[2/6] Creating backup..."
    BDIR=$(ssh -o BatchMode=yes "$host" '
        BDIR="/root/backup-antiddos-$(date +%Y%m%d-%H%M%S)"
        sudo mkdir -p "$BDIR"
        sudo chmod 700 "$BDIR"
        sudo nft list ruleset > "$BDIR/nftables-ruleset.nft" 2>/dev/null || true
        sudo iptables-save > "$BDIR/iptables-save.v4" 2>/dev/null || true
        sudo ip6tables-save > "$BDIR/iptables-save.v6" 2>/dev/null || true
        [ -d /etc/sysctl.d ] && sudo cp -a /etc/sysctl.d "$BDIR/"
        [ -f /etc/sysctl.conf ] && sudo cp -a /etc/sysctl.conf "$BDIR/"
        [ -d /etc/fail2ban ] && sudo cp -a /etc/fail2ban "$BDIR/"
        echo "$BDIR"
    ')
    echo "Backup saved to: $BDIR on $host"

    # 3. Create Rollback Script on Host
    [[ "$BDIR" =~ ^/root/backup-antiddos-[0-9]{8}-[0-9]{6}$ ]] || { echo "ERROR: unexpected backup dir: $BDIR" >&2; exit 1; }
    echo "[3/6] Generating rollback script on $host..."
    ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "$host" "sudo bash -c 'cat > $(printf '%q' "$BDIR")/rollback.sh << \"EOF\"
#!/bin/bash
set -eu
echo \"[ROLLBACK] Restoring from $BDIR...\"
rm -f /etc/sysctl.d/99-antiddos.conf
[ -d \"$BDIR/sysctl.d\" ] && cp -a \"$BDIR/sysctl.d/\"* /etc/sysctl.d/
sysctl --system >/dev/null 2>&1 || true
[ -f \"$BDIR/iptables-save.v4\" ] && iptables-restore < \"$BDIR/iptables-save.v4\" || true
[ -f \"$BDIR/iptables-save.v6\" ] && ip6tables-restore < \"$BDIR/iptables-save.v6\" || true
systemctl restart fail2ban 2>/dev/null || true
echo \"[ROLLBACK] Completed.\"
EOF
chmod 700 $(printf '%q' "$BDIR")/rollback.sh
'"

    # 4. Generate & Deploy Sysctl Tuning (calibrated to RAM)
    echo "[4/6] Deploying sysctl baseline..."
    ssh -o BatchMode=yes "$host" '
        MEM_MB=$(free -m | awk "/Mem:/{print \$2}")
        CT_MAX=262144
        if [ "$MEM_MB" -lt 1500 ]; then
            CT_MAX=131072
        fi

        sudo bash -c "cat > /etc/sysctl.d/99-antiddos.conf << EOF
# Anti-DDoS and Network Stack Hardening
# Managed by DEYTT Security Baseline

net.ipv4.tcp_syncookies = 1
net.ipv4.tcp_max_syn_backlog = 32768
net.core.somaxconn = 65535
net.ipv4.tcp_synack_retries = 2
net.ipv4.tcp_syn_retries = 3

net.ipv4.tcp_fin_timeout = 15
net.ipv4.tcp_rfc1337 = 1
net.ipv4.tcp_tw_reuse = 1
net.ipv4.tcp_max_tw_buckets = 262144

net.core.netdev_max_backlog = 16384

net.netfilter.nf_conntrack_max = \$CT_MAX
net.netfilter.nf_conntrack_tcp_timeout_established = 7200
net.netfilter.nf_conntrack_tcp_timeout_syn_recv = 20
net.netfilter.nf_conntrack_tcp_timeout_time_wait = 30
net.netfilter.nf_conntrack_tcp_timeout_fin_wait = 30
net.netfilter.nf_conntrack_tcp_timeout_close_wait = 30
net.netfilter.nf_conntrack_udp_timeout = 30
net.netfilter.nf_conntrack_udp_timeout_stream = 180
EOF
sysctl -p /etc/sysctl.d/99-antiddos.conf
"
    '

    # 5. Fail2ban whitelist loopback
    echo "[5/6] Securing fail2ban..."
    ssh -o BatchMode=yes "$host" '
        if [ -f /etc/fail2ban/jail.local ]; then
            if ! grep -q "ignoreip" /etc/fail2ban/jail.local; then
                sudo sed -i "/^\[DEFAULT\]/a ignoreip = 127.0.0.1/8 ::1" /etc/fail2ban/jail.local
                sudo systemctl reload fail2ban 2>/dev/null || true
            fi
        fi
    '

    # 6. Install Diagnostic Tool
    echo "[6/6] Verifying..."
    ssh -o BatchMode=yes "$host" "
        sudo sysctl net.ipv4.tcp_syncookies \
                    net.ipv4.tcp_max_syn_backlog \
                    net.netfilter.nf_conntrack_max
    "
    echo "SUCCESS: $host hardened successfully."
}

case "$MODE" in
    --check)
        [[ -n "$TARGET_HOST" ]] || usage
        check_host "$TARGET_HOST"
        ;;
    --apply)
        [[ -n "$TARGET_HOST" ]] || usage
        apply_host "$TARGET_HOST"
        ;;
    --all-check)
        for h in "${KNOWN_HOSTS[@]}"; do
            check_host "$h"
            echo ""
        done
        ;;
    --rollback)
        [[ -n "$TARGET_HOST" ]] && [[ -n "${3:-}" ]] || usage
        BACKUP_DIR="$3"
        [[ "$BACKUP_DIR" =~ ^/root/backup-antiddos-[0-9]{8}-[0-9]{6}$ ]] || { echo "ERROR: invalid backup dir format" >&2; exit 1; }
        echo "Rolling back $TARGET_HOST using $BACKUP_DIR..."
        ssh -o BatchMode=yes -o StrictHostKeyChecking=yes "$TARGET_HOST" "sudo $(printf '%q' "$BACKUP_DIR")/rollback.sh"
        ;;
    *)
        usage
        ;;
esac
