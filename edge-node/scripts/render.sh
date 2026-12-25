#!/usr/bin/env bash
set -Eeuo pipefail

source "$(dirname "$0")/common.sh"
load_env
command -v envsubst >/dev/null || die "нужен envsubst (пакет gettext-base)"

GENERATED="$EDGE_ROOT/generated"
install -d -m 0755 "$GENERATED/hysteria" "$GENERATED/nginx" "$GENERATED/xray" "$GENERATED/www"

EDGE_TROJAN_DOMAIN=${EDGE_TROJAN_DOMAIN:-} \
    envsubst '${EDGE_DOMAIN} ${EDGE_TROJAN_DOMAIN}' \
    < "$EDGE_ROOT/templates/nginx.conf.tpl" > "$GENERATED/nginx/edge.conf"
install -m 0644 "$EDGE_ROOT/templates/nginx-main.conf" "$GENERATED/nginx/nginx.conf"
install -m 0644 "$EDGE_ROOT/templates/xray.json" "$GENERATED/xray/config.json"

cover_lang="${EDGE_COVER_LANG:-}"
if [ -z "$cover_lang" ]; then
    case "${EDGE_DOMAIN:-}" in
        it.*|tr-it.*) cover_lang=it ;;
        fl.*|fi.*|tr-fi.*) cover_lang=fi ;;
        nl.*|tr-nl.*) cover_lang=nl ;;
        ru.*|tr-ru.*|front.*) cover_lang=ru ;;
        *) cover_lang=de ;;
    esac
fi
[ -f "$EDGE_ROOT/templates/transport-cover/${cover_lang}.html" ] || die "не найден шаблон подложки для языка $cover_lang"
install -d -m 0755 "$GENERATED/transport-cover"
install -m 0644 "$EDGE_ROOT/templates/transport-cover/"*.html "$GENERATED/transport-cover/"
install -m 0644 "$EDGE_ROOT/templates/transport-cover/${cover_lang}.html" "$GENERATED/transport-cover/index.html"

render_hysteria() {
    local name=$1 port=$2 stats_port=$3
    local obfs_config=""
    if [ -n "${HYSTERIA_OBFS_PASSWORD:-}" ]; then
        printf -v obfs_config 'obfs:\n  type: salamander\n  salamander:\n    password: %s\n' "$HYSTERIA_OBFS_PASSWORD"
    fi
    HY_PORT=$port STATS_PORT=$stats_port OBFS_CONFIG=$obfs_config \
        envsubst '${EDGE_DOMAIN} ${AUTH_URL} ${HY_PORT} ${STATS_PORT} ${OBFS_CONFIG}' \
        < "$EDGE_ROOT/templates/hysteria.yaml.tpl" \
        > "$GENERATED/hysteria/${name}.yaml"
    chmod 0600 "$GENERATED/hysteria/${name}.yaml"
}

render_hysteria apple_proxy 8443 10001
render_hysteria yandex_proxy 8447 10003
render_hysteria google_proxy 8445 10002

echo "Конфиги созданы в $GENERATED"
