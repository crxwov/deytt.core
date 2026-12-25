#!/usr/bin/env bash
set -Eeuo pipefail

EDGE_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ENV_FILE=${ENV_FILE:-"$EDGE_ROOT/.env"}

die() {
    echo "ERROR: $*" >&2
    exit 1
}

require_root() {
    [ "$(id -u)" -eq 0 ] || die "запустите скрипт через sudo"
}

load_env() {
    [ -f "$ENV_FILE" ] || die "создайте $ENV_FILE из .env.example"
    set -a
    # shellcheck disable=SC1090
    source "$ENV_FILE"
    set +a
    : "${EDGE_DOMAIN:?EDGE_DOMAIN не задан}"
    : "${AUTH_URL:?AUTH_URL не задан}"
}

detect_ssh_port() {
    if [ -z "${SSH_PORT:-}" ]; then
        SSH_PORT=$(sshd -T 2>/dev/null | awk '$1 == "port" {print $2; exit}')
        SSH_PORT=${SSH_PORT:-22}
        export SSH_PORT
    fi
}

check_dns() {
    getent ahostsv4 "$EDGE_DOMAIN" >/dev/null || die "DNS для $EDGE_DOMAIN не найден"
    if [ -n "${EDGE_TROJAN_DOMAIN:-}" ]; then
        getent ahostsv4 "$EDGE_TROJAN_DOMAIN" >/dev/null \
            || die "DNS для $EDGE_TROJAN_DOMAIN не найден"
    fi
}

install_packages() {
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y --no-install-recommends "$@"
}

issue_certificate() {
    install -d -m 0755 /var/www/certbot
    local cert="/etc/letsencrypt/live/$EDGE_DOMAIN/fullchain.pem"
    local expand_existing=false
    if [ -s "$cert" ]; then
        if [ -z "${EDGE_TROJAN_DOMAIN:-}" ] \
            || openssl x509 -in "$cert" -noout -ext subjectAltName \
                | grep -Fq "DNS:$EDGE_TROJAN_DOMAIN"; then
            return
        fi
        expand_existing=true
    fi
    certbot_args=(certonly --non-interactive --agree-tos --cert-name "$EDGE_DOMAIN" --domain "$EDGE_DOMAIN")
    if [ "$expand_existing" = true ]; then
        local webroot=/var/www/certbot
        if [ -d /opt/deytt-edge/generated/www ]; then
            webroot=/opt/deytt-edge/generated/www
        fi
        certbot_args+=(--expand --webroot --webroot-path "$webroot")
    else
        certbot_args+=(--standalone)
    fi
    if [ -n "${EDGE_TROJAN_DOMAIN:-}" ]; then
        certbot_args+=(--domain "$EDGE_TROJAN_DOMAIN")
    fi
    if [ -n "${LE_EMAIL:-}" ]; then
        certbot_args+=(--email "$LE_EMAIL")
    else
        certbot_args+=(--register-unsafely-without-email)
    fi
    certbot "${certbot_args[@]}"
}
