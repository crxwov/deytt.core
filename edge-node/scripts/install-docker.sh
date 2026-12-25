#!/usr/bin/env bash
set -Eeuo pipefail

source "$(dirname "$0")/common.sh"
require_root
load_env
detect_ssh_port
check_dns

install_packages ca-certificates certbot curl gettext-base openssl ufw
systemctl stop nginx 2>/dev/null || true
issue_certificate

if ! command -v docker >/dev/null; then
    tmp_dir=$(mktemp -d)
    trap 'rm -rf "$tmp_dir"' EXIT
    curl -fsSL --proto '=https' --tlsv1.2 \
        https://raw.githubusercontent.com/docker/docker-install/2b32480025b223ebfddae9a3a8bef09027680f53/install.sh \
        -o "$tmp_dir/get-docker.sh"
    sh "$tmp_dir/get-docker.sh"
fi
docker compose version >/dev/null || die "нужен Docker Compose v2"

sync_user=${SUDO_USER:-}
if [ -n "$sync_user" ] && [ "$sync_user" != root ]; then
    [[ "$sync_user" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "некорректный SUDO_USER"
    getent passwd "$sync_user" >/dev/null || die "пользователь синхронизации не найден"
    config_group=$(getent group 65532 | cut -d: -f1 || true)
    if [ -z "$config_group" ]; then
        groupadd --gid 65532 deytt-edge-config
        config_group=deytt-edge-config
    fi
    usermod -aG "$config_group" "$sync_user"
    guard_source="$(dirname "$EDGE_ROOT")/vpn-admin/app/scripts/xray_config_guard.py"
    [ -f "$guard_source" ] || die "не найден общий Xray config guard"
    install -d -m 0755 /usr/local/libexec
    install -o root -g root -m 0644 "$guard_source" /usr/local/libexec/deytt-edge-xray-config-guard.py
    install -o root -g root -m 0755 "$EDGE_ROOT/scripts/deytt-edge-xray-sync-activate" \
        /usr/local/sbin/deytt-edge-xray-sync-activate
    printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/deytt-edge-xray-sync-activate *\n' "$sync_user" \
        > /etc/sudoers.d/deytt-edge-xray-sync
    chmod 0440 /etc/sudoers.d/deytt-edge-xray-sync
    visudo -cf /etc/sudoers.d/deytt-edge-xray-sync >/dev/null
fi

"$EDGE_ROOT/scripts/render.sh"

install_root=/opt/deytt-edge
install -d -m 0755 "$install_root"
cp -a "$EDGE_ROOT/generated" "$install_root/"
install -d -o root -g 65532 -m 0750 /usr/local/etc/xray
chown root:65532 /usr/local/etc/xray
chmod 0750 /usr/local/etc/xray
if [ ! -s /usr/local/etc/xray/config.json ]; then
    install -o root -g 65532 -m 0640 "$EDGE_ROOT/generated/xray/config.json" \
        /usr/local/etc/xray/config.json
fi
chown root:65532 /usr/local/etc/xray/config.json
chmod 0640 /usr/local/etc/xray/config.json
install -m 0644 "$EDGE_ROOT/docker-compose.yml" "$install_root/docker-compose.yml"
install -m 0600 "$ENV_FILE" "$install_root/.env"
install -m 0755 "$EDGE_ROOT/scripts/reload-docker.sh" "$install_root/reload-docker.sh"
install -m 0755 "$EDGE_ROOT/scripts/certbot-pre-docker.sh" "$install_root/certbot-pre-docker.sh"
install -m 0755 "$EDGE_ROOT/scripts/certbot-post-docker.sh" "$install_root/certbot-post-docker.sh"

# XHTTP is terminated by nginx on loopback and then proxied to the container.
# Keep local proxy traffic explicit on images whose UFW before-input policy
# omits loopback.
ufw allow in on lo comment 'Loopback for local proxying'
ufw allow "$SSH_PORT/tcp" comment 'SSH'
ufw allow 80/tcp comment 'ACME and HTTPS redirect'
ufw allow 443/tcp comment 'VLESS and Trojan TLS WebSocket'
ufw allow 8443/tcp comment 'VLESS Reality RU-DE bridge'
ufw allow 8443/udp comment 'Hysteria Apple'
ufw allow 8445/udp comment 'Hysteria Google'
ufw allow 8447/udp comment 'Hysteria Yandex'
ufw --force enable

docker compose --env-file "$install_root/.env" -f "$install_root/docker-compose.yml" up -d
install -m 0755 "$install_root/reload-docker.sh" \
    /etc/letsencrypt/renewal-hooks/deploy/deytt-edge-reload
install -m 0755 "$install_root/certbot-pre-docker.sh" \
    /etc/letsencrypt/renewal-hooks/pre/deytt-edge-stop
install -m 0755 "$install_root/certbot-post-docker.sh" \
    /etc/letsencrypt/renewal-hooks/post/deytt-edge-start

ENV_FILE="$install_root/.env" "$install_root/reload-docker.sh" --verify-only
echo "Docker edge-узел установлен в $install_root."
echo "Реплику регистрируйте с --xray-mode docker для синхронизации пользователей."
