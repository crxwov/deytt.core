#!/usr/bin/env bash
set -Eeuo pipefail

source "$(dirname "$0")/common.sh"
require_root
load_env
detect_ssh_port
check_dns

install_packages ca-certificates certbot curl gettext-base jq nginx openssl ufw unzip

systemctl stop nginx 2>/dev/null || true
issue_certificate

# XHTTP keeps long-lived HTTP/2 streams. The distro default of 768
# connections causes intermittent upstream timeouts before Xray accepts them.
NGINX_WORKER_CONNECTIONS=4096
NGINX_WORKER_NOFILE=65535
sed -i -E \
    "s/^[[:space:]]*worker_connections[[:space:]]+[0-9]+;/    worker_connections ${NGINX_WORKER_CONNECTIONS};/" \
    /etc/nginx/nginx.conf
if grep -qE '^[[:space:]]*worker_rlimit_nofile[[:space:]]' /etc/nginx/nginx.conf; then
    sed -i -E \
        "s/^[[:space:]]*worker_rlimit_nofile[[:space:]]+[0-9]+;/worker_rlimit_nofile ${NGINX_WORKER_NOFILE};/" \
        /etc/nginx/nginx.conf
else
    sed -i \
        "/^[[:space:]]*worker_processes[[:space:]]/a worker_rlimit_nofile ${NGINX_WORKER_NOFILE};" \
        /etc/nginx/nginx.conf
fi

tmp_dir=$(mktemp -d)
trap 'rm -rf "$tmp_dir"' EXIT

curl -fsSL --proto '=https' --tlsv1.2 \
    https://raw.githubusercontent.com/XTLS/Xray-install/e741a4f56d368afbb9e5be3361b40c4552d3710d/install-release.sh \
    -o "$tmp_dir/install-xray.sh"
bash "$tmp_dir/install-xray.sh" install --version "$XRAY_VERSION"

curl -fsSL --proto '=https' --tlsv1.2 \
    https://get.hy2.sh/install_server.sh -o "$tmp_dir/install-hysteria.sh"
echo "2cc5d1c62f132f30c07e75d972144aa5d61ef59f547a04a537e2d9ac505b4344  $tmp_dir/install-hysteria.sh" \
    | sha256sum --check --status
bash "$tmp_dir/install-hysteria.sh" --version "$HYSTERIA_VERSION"

"$EDGE_ROOT/scripts/render.sh"
if [ -s /usr/local/etc/xray/config.json ]; then
    # Повторная установка не должна обнулить уже синхронизированные UUID.
    install -m 0644 /usr/local/etc/xray/config.json "$EDGE_ROOT/generated/xray/config.json"
fi
install -D -o root -g root -m 0644 "$EDGE_ROOT/generated/xray/config.json" \
    /usr/local/etc/xray/config.json
install -d -o root -g root -m 0755 /var/www/deytt-transport-cover
install -o root -g root -m 0644 "$EDGE_ROOT/generated/transport-cover/"*.html \
    /var/www/deytt-transport-cover/
install -D -o root -g root -m 0644 "$EDGE_ROOT/generated/nginx/edge.conf" \
    /etc/nginx/sites-available/deytt-edge
ln -sfn /etc/nginx/sites-available/deytt-edge /etc/nginx/sites-enabled/deytt-edge
rm -f /etc/nginx/sites-enabled/default

for profile in apple_proxy yandex_proxy google_proxy; do
    install -D -o root -g root -m 0600 \
        "$EDGE_ROOT/generated/hysteria/$profile.yaml" "/etc/hysteria/$profile.yaml"
done

/usr/local/bin/xray run -test -config /usr/local/etc/xray/config.json
nginx -t

# XHTTP is terminated by nginx on loopback and then proxied to Xray.  UFW's
# default before-input policy on some images omits loopback, which leaves the
# local 10443 SYN queue stuck and makes public TLS hang before Xray sees it.
ufw allow in on lo comment 'Loopback for local proxying'
ufw allow "$SSH_PORT/tcp" comment 'SSH'
ufw allow 80/tcp comment 'ACME and HTTPS redirect'
ufw allow 443/tcp comment 'VLESS XHTTP'
ufw allow 8443/tcp comment 'VLESS REALITY bridge'
ufw allow 8443/udp comment 'Hysteria Apple'
ufw allow 8445/udp comment 'Hysteria Google'
ufw allow 8447/udp comment 'Hysteria Yandex'
ufw --force enable

systemctl enable --now nginx xray
for profile in apple_proxy yandex_proxy google_proxy; do
    systemctl enable --now "hysteria-server@$profile.service"
done

install -D -o root -g root -m 0755 "$EDGE_ROOT/scripts/reload-native.sh" \
    /etc/letsencrypt/renewal-hooks/deploy/deytt-edge-reload
install -D -o root -g root -m 0755 "$EDGE_ROOT/scripts/certbot-pre-native.sh" \
    /etc/letsencrypt/renewal-hooks/pre/deytt-edge-stop
install -D -o root -g root -m 0755 "$EDGE_ROOT/scripts/certbot-post-native.sh" \
    /etc/letsencrypt/renewal-hooks/post/deytt-edge-start

"$EDGE_ROOT/scripts/verify.sh" native
echo "Edge-узел установлен. Добавьте его в EDGE_NODES_JSON и XRAY_REPLICAS_JSON центрального сервера."
