#!/bin/sh
# provision-regional-reality-edge.sh — перевести 443 edge-узла под nginx stream
# для региональных VLESS REALITY-строк (self-SNI флота).
#
# Публичный TCP 443 принимает nginx stream; по SNI он решает, куда идти:
#   SNI == ru.deytt.space (маска флота) -> Xray reality на 127.0.0.1:9444;
#   любой другой SNI                    -> обычные HTTPS-вхосты на 127.0.0.1:10443.
# Сертификат маски лежит только на RU-узле (владельце ru.deytt.space), поэтому
# на остальных узлах Reality target остаётся ru.deytt.space:443, а на самом RU
# переопределяется sync-ом на 127.0.0.1:10443 (reality_target в
# XRAY_REPLICAS_JSON), иначе Reality зациклится на собственный stream.
#
# Хост-nginx (RU):
#   sh provision-regional-reality-edge.sh
# Docker-edge (FI/IT, контейнеры в network_mode: host):
#   NGINX_CONF=/opt/deytt-edge/generated/nginx/nginx.conf \
#   VHOSTS=/opt/deytt-edge/generated/nginx/edge.conf \
#   ACCESS_LOG=/dev/stderr \
#   TEST_CMD="docker exec deytt-edge-nginx-1 nginx -t" \
#   RELOAD_CMD="docker compose --env-file /opt/deytt-edge/.env -f /opt/deytt-edge/docker-compose.yml restart nginx" \
#   sh provision-regional-reality-edge.sh
#
# На RU stream-модуль динамический: apt-get install libnginx-mod-stream, если
# /usr/lib/nginx/modules/ngx_stream_module.so отсутствует. Docker-образы
# edge-узлов собираются с --with-stream, им пакет не нужен.
#
# Идемпотентен: повторный запуск не дублирует stream-блок и не трогает готовый
# конфиг. Изменённые файлы копируются в *.pre-reality-<stamp>; при провале
# валидации конфигурация восстанавливается автоматически.

set -eu

REALITY_SNI="${REALITY_SNI:-front.deytt.space}"
REALITY_LEGACY_SNI="${REALITY_LEGACY_SNI:-ru.deytt.space}"
REALITY_BACKEND="${REALITY_BACKEND:-127.0.0.1:9444}"
NGINX_HTTPS_BACKEND="${NGINX_HTTPS_BACKEND:-127.0.0.1:10443}"
ACCESS_LOG="${ACCESS_LOG:-off}"
NGINX_CONF="${NGINX_CONF:-/etc/nginx/nginx.conf}"
VHOSTS="${VHOSTS:-/etc/nginx/sites-available/*}"
TEST_CMD="${TEST_CMD:-nginx -t}"
RELOAD_CMD="${RELOAD_CMD:-systemctl restart nginx}"
STAMP=$(date +%Y%m%d)

# Базовый конфиг должен быть валиден до правок: иначе откат после провала
# вернёт изначально сломанное состояние, и это останется незамеченным.
if ! $TEST_CMD >/dev/null 2>&1; then
    echo "nginx -t already failing; fix the base config first" >&2
    exit 1
fi

for file in $NGINX_CONF $VHOSTS; do
    cp -a "$file" "$file.pre-reality-$STAMP"
done

# 1) 443-вхосты уходят на loopback, их IPv6-слушатели убираются:
#    [::]:443 отныне слушает stream-фронт.
for file in $VHOSTS; do
    sed -i -E \
        -e "s/^([[:space:]]*)listen[[:space:]]+443[[:space:]]+ssl([[:space:]]+http2)?;[[:space:]]*$/\1listen ${NGINX_HTTPS_BACKEND} ssl\2;/" \
        -e "/^[[:space:]]*listen[[:space:]]+\[::\]:443[[:space:]]+ssl([[:space:]]+http2)?;[[:space:]]*$/d" \
        "$file"
done

# 2) stream-фронт. log_format повторяет stream-auto-pick.conf (NL): без
#    $upstream_bytes_* «пинг есть, интернета нет» неотличим от «не дошло».
if ! grep -q '^stream {' "$NGINX_CONF"; then
cat >> "$NGINX_CONF" <<EOF

stream {
    # Региональный VLESS REALITY: self-SNI ${REALITY_SNI} уходит в Xray
    # (${REALITY_BACKEND}); остальные SNI — в HTTPS-вхосты на
    # ${NGINX_HTTPS_BACKEND}. Reality для не-VPN клиентов прозрачно форвардит
    # соединение в target, поэтому сайт/Gitea на том же порту не страдают.
    map \$ssl_preread_server_name \$deytt_stream_backend {
        default              ${NGINX_HTTPS_BACKEND};
        ${REALITY_SNI}       ${REALITY_BACKEND};
        ${REALITY_LEGACY_SNI} ${REALITY_BACKEND};
    }
    server {
        listen 443;
        listen [::]:443;
        proxy_pass \$deytt_stream_backend;
        ssl_preread on;
        proxy_connect_timeout 10s;
        proxy_timeout 24h;
        access_log ${ACCESS_LOG};
    }
}
EOF
fi

# 3) валидация; при провале — откат всех затронутых файлов.
if $TEST_CMD; then
    sh -c "$RELOAD_CMD"
    echo CONVERT_OK
else
    for file in $NGINX_CONF $VHOSTS; do
        cp -a "$file.pre-reality-$STAMP" "$file"
    done
    $TEST_CMD
    sh -c "$RELOAD_CMD" 2>/dev/null || true
    echo CONVERT_FAILED_RESTORED >&2
    exit 1
fi
