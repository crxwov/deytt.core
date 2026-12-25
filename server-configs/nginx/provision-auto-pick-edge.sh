#!/bin/sh
# provision-auto-pick-edge.sh — подготовить edge-узел к VLESS TCP+TLS автоподбора.
#
# Узел должен отдавать один и тот же endpoint на одном порту с центральным NL:
# публичный TCP 443 принимает nginx stream, по SNI он решает, куда идти:
#   SNI == auto.deytt.space -> Xray (raw TCP+TLS, termination внутри Xray)
#   любой другой SNI        -> nginx http на 127.0.0.1:10443 (привычный XHTTP/Trojan)
# Поэтому http-блоки на 443 переносятся на loopback-порт, а не удаляются.
#
# Запуск на самом узле от root:  sh provision-auto-pick-edge.sh
# Только обновить сертификат :  sh provision-auto-pick-edge.sh --install-cert /root/auto-pick-cert
#
# Идемпотентен: повторный запуск не дублирует stream-блок и не трогает готовый конфиг.
# Все изменённые файлы nginx копируются в /root/auto-pick-edge-backup.<timestamp>/;
# при провале `nginx -t` конфигурация восстанавливается автоматически.

set -eu

SNI="${AUTO_PICK_SNI:-auto.deytt.space}"
XRAY_BACKEND="${VLESS_TCP_TLS_BACKEND:-127.0.0.1:9443}"
# Reality-транспорт автоподбора маскируется под чужой SNI, и маршрутизировать его
# должен именно stream. Значения совпадают с AUTO_PICK_REALITY_SNI/_BACKEND_PORT.
REALITY_SNI="${AUTO_PICK_REALITY_SNI:-vkvideo.ru}"
REALITY_BACKEND="${VLESS_REALITY_BACKEND:-127.0.0.1:9444}"
# on — публиковать в stream сырые транспорты автоподбора (TCP+TLS / REALITY).
# off — SNI endpoint'а остаётся у Nginx, то есть у строки транспорт XHTTP.
STREAM_RAW_ROUTES="${AUTO_PICK_STREAM_RAW_ROUTES:-off}"
NGINX_HTTPS_BACKEND="${NGINX_HTTPS_BACKEND:-127.0.0.1:10443}"
PICK_CERT="${AUTO_PICK_CERT:-/etc/hysteria/auto-pick-fullchain.pem}"
PICK_KEY="${AUTO_PICK_KEY:-/etc/hysteria/auto-pick-privkey.pem}"
CERT_SOURCE_DIR="${AUTO_PICK_CERT_SOURCE_DIR:-/etc/hysteria/auto-pick}"
NGINX_CONF="/etc/nginx/nginx.conf"
STREAM_DIR="/etc/nginx/stream.d"
STREAM_CONF="$STREAM_DIR/stream-auto-pick.conf"
STAMP=$(date +%s)
BACKUP_ROOT="/root/auto-pick-edge-backup.$STAMP"

# Группа, от имени которой Xray сможет прочитать ключ. На NL это hysteria,
# на узлах без Hysteria создаётся отдельная xray-cert.
detect_cert_group() {
    if getent group hysteria >/dev/null 2>&1; then
        echo hysteria
        return
    fi
    if getent group xray-cert >/dev/null 2>&1; then
        echo xray-cert
        return
    fi
    echo xray-cert-new
}

ensure_cert_group() {
    group=$(detect_cert_group)
    if [ "$group" = "xray-cert-new" ]; then
        group=xray-cert
        getent group "$group" >/dev/null 2>&1 || groupadd --system "$group"
    fi
    dropin=/etc/systemd/system/xray.service.d/10-auto-pick-cert.conf
    # nobody не состоит в группах по умолчанию, поэтому доступ выдаётся через
    # SupplementaryGroups. Повторный запуск не должен плодить drop-in, если
    # группа уже назначена (в нём же или в основном юните, как на NL).
    if grep -qs "SupplementaryGroups=.*$group" "$dropin" 2>/dev/null; then
        :
    elif systemctl show xray -p SupplementaryGroups --value 2>/dev/null \
            | tr ' ' '\n' | grep -qx "$group"; then
        :
    else
        install -d -m 0755 /etc/systemd/system/xray.service.d
        printf '[Service]\nSupplementaryGroups=%s\n' "$group" > "$dropin"
        systemctl daemon-reload
        # stdout зарезервирован под имя группы: её возвращают через command substitution.
        echo "drop-in xray.service.d/10-auto-pick-cert.conf добавлен (группа $group)" >&2
    fi
    echo "$group"
}

install_cert() {
    src_dir="${1:-$CERT_SOURCE_DIR}"
    group=$(ensure_cert_group)
    full="$src_dir/fullchain.pem"
    key="$src_dir/privkey.pem"
    if [ ! -f "$full" ] || [ ! -f "$key" ]; then
        echo "Не найдены $full или $key" >&2
        return 1
    fi
    if ! openssl x509 -in "$full" -noout -checkend 86400 >/dev/null 2>&1; then
        echo "Сертификат $full истёк или истечёт менее чем за сутки" >&2
        return 1
    fi
    cert_cn=$(openssl x509 -in "$full" -noout -subject | sed -n 's/.*CN *= *//p')
    [ "$cert_cn" = "$SNI" ] || echo "ВНИМАНИЕ: CN сертификата ($cert_cn) не совпадает с SNI ($SNI)"
    install -d -m 0755 "$(dirname "$PICK_CERT")"
    install -o root -g "$group" -m 0644 "$full" "$PICK_CERT"
    install -o root -g "$group" -m 0640 "$key" "$PICK_KEY"
    echo "Сертификат установлен: $PICK_CERT (группа $group)"
}

backup_nginx() {
    install -d -m 0700 "$BACKUP_ROOT/nginx-sites-enabled" "$BACKUP_ROOT/nginx-conf-d"
    if [ -f "$NGINX_CONF" ]; then
        cp -a "$NGINX_CONF" "$BACKUP_ROOT/nginx.conf"
    fi
    for f in /etc/nginx/sites-enabled/*; do
        [ -f "$f" ] || continue
        cp -a "$f" "$BACKUP_ROOT/nginx-sites-enabled/"
    done
    for f in /etc/nginx/conf.d/*.conf; do
        [ -f "$f" ] || continue
        cp -a "$f" "$BACKUP_ROOT/nginx-conf-d/"
    done
    if [ -d "$STREAM_DIR" ]; then
        cp -a "$STREAM_DIR" "$BACKUP_ROOT/stream.d"
    fi
    echo "Резервные копии nginx: $BACKUP_ROOT"
}

restore_nginx() {
    [ -d "$BACKUP_ROOT" ] || return 0
    if [ -f "$BACKUP_ROOT/nginx.conf" ]; then
        cp -a "$BACKUP_ROOT/nginx.conf" "$NGINX_CONF"
    fi
    for dir in nginx-sites-enabled nginx-conf-d; do
        target="/etc/nginx/$(printf '%s' "$dir" | sed 's/^nginx-//')"
        for f in "$BACKUP_ROOT/$dir"/*; do
            [ -f "$f" ] || continue
            cp -a "$f" "$target/$(basename "$f")"
        done
    done
    if [ -d "$BACKUP_ROOT/stream.d" ]; then
        rm -rf "$STREAM_DIR"
        cp -a "$BACKUP_ROOT/stream.d" "$STREAM_DIR"
    else
        rm -f "$STREAM_CONF"
    fi
    echo "Конфигурация nginx восстановлена из $BACKUP_ROOT" >&2
}

ensure_stream_module() {
    if ! nginx -V 2>&1 | grep -q -- '--with-stream'; then
        echo "nginx собран без stream-модуля — проксирование по SNI невозможно" >&2
        return 1
    fi
    if nginx -V 2>&1 | grep -q -- '--with-stream=dynamic'; then
        if ! ls /usr/lib/nginx/modules/ngx_stream_module.so >/dev/null 2>&1 \
            && ! ls /usr/lib64/nginx/modules/ngx_stream_module.so >/dev/null 2>&1; then
            echo "Устанавливаю динамический stream-модуль"
            DEBIAN_FRONTEND=noninteractive apt-get install -y libnginx-mod-stream
            # Пакет кладёт conf в modules-enabled; nginx.conf узла уже их подключает.
            grep -qs 'modules-enabled' "$NGINX_CONF" \
                || printf 'include /etc/nginx/modules-enabled/*.conf;\n' >> "$NGINX_CONF"
        fi
    fi
}

write_stream_conf() {
    install -d -m 0755 "$STREAM_DIR"
    source_conf="${SCRIPT_DIR}/stream-auto-pick.conf"
    if [ -f "$source_conf" ]; then
        install -o root -g root -m 0644 "$source_conf" "$STREAM_CONF"
        echo "stream-конфиг скопирован из $source_conf"
        return
    fi
    # Фолбэк совпадает с server-configs/nginx/stream-auto-pick.conf из репозитория,
    # чтобы узел можно было подготовить одним файлом без всего репозитория.
    # Маршруты сырых транспортов по умолчанию закомментированы: строка автоподбора
    # публикуется как XHTTP через Nginx, и SNI endpoint'а должен доставаться блоку
    # на 10443. Включается AUTO_PICK_STREAM_RAW_ROUTES=on (см. комментарии ниже).
    raw_route_prefix=""
    case "${STREAM_RAW_ROUTES:-off}" in
        on|1|true) ;;
        *) raw_route_prefix="# " ;;
    esac
    cat > "$STREAM_CONF" <<EOF
# Route the dedicated auto-pick SNI to Xray while regular HTTPS remains Nginx.
map \$ssl_preread_server_name \$deytt_stream_backend {
    default $NGINX_HTTPS_BACKEND;
    ${raw_route_prefix}$SNI $XRAY_BACKEND;
    ${raw_route_prefix}$REALITY_SNI $REALITY_BACKEND;
}

server {
    listen 443;
    listen [::]:443;
    proxy_pass \$deytt_stream_backend;
    ssl_preread on;
    proxy_connect_timeout 10s;
    proxy_timeout 24h;
    access_log off;
}
EOF
    echo "stream-конфиг сгенерирован: $STREAM_CONF"
}

ensure_stream_block() {
    if grep -qs '^[[:space:]]*stream[[:space:]]*{' "$NGINX_CONF"; then
        echo "stream-блок уже объявлен в $NGINX_CONF"
        return
    fi
    cat >> "$NGINX_CONF" <<'EOF'

stream {
    include /etc/nginx/stream.d/*.conf;
}
EOF
    echo "stream-блок добавлен в $NGINX_CONF"
}

move_http_off_443() {
    # Резервные копии внутри sites-enabled подключаются glob-ом и оставили бы
    # второй server на 443, который конфликтует с stream-листенером.
    for f in /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*; do
        [ -f "$f" ] || continue
        case "$(basename "$f")" in
            *.pre-*|*.bak|*.old|*.dpkg-*)
                mkdir -p "$BACKUP_ROOT/disabled"
                mv "$f" "$BACKUP_ROOT/disabled/"
                echo "убран из sites-enabled: $(basename "$f")"
                ;;
        esac
    done
    for f in /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*.conf; do
        [ -f "$f" ] || continue
        grep -qE '^[[:space:]]*listen[[:space:]]+(\[::\]:)?443[[:space:]]' "$f" || continue
        sed -i -E \
            -e 's/^([[:space:]]*)listen[[:space:]]+443([[:space:]])(.*)$/\1listen 127.0.0.1:10443\2\3/' \
            -e '/^[[:space:]]*listen[[:space:]]+\[::\]:443[[:space:]]/d' \
            "$f"
        echo "порт 443 -> 127.0.0.1:10443 в $(basename "$f")"
    done
}

nginx_ok() {
    if ! nginx -t >/tmp/auto-pick-nginx-test.log 2>&1; then
        tail -5 /tmp/auto-pick-nginx-test.log >&2
        return 1
    fi
    return 0
}

restart_services() {
    # Динамический модуль подгружается только полным рестартом, reload не хватит.
    if [ "${NGINX_FULL_RESTART:-1}" = "1" ]; then
        systemctl restart nginx
    else
        systemctl reload nginx
    fi
    systemctl try-restart xray
    systemctl is-active --quiet nginx || { echo "nginx неактивен после рестарта" >&2; return 1; }
    systemctl is-active --quiet xray || echo "ВНИМАНИЕ: xray неактивен после рестарта"
}

report() {
    echo "== listeners =="
    ss -ltn 2>/dev/null | grep -E ':(443|10443|9443)\b' || true
    echo "== TLS по SNI =="
    for sni in "$SNI" de.deytt.space; do
        printf '%s -> ' "$sni"
        timeout 10 openssl s_client -connect 127.0.0.1:443 -servername "$sni" -brief </dev/null 2>&1 \
            | grep -E 'Peer certificate|Verification|CONNECTED|error' | head -2 | tr '\n' ' '
        echo
    done
}

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" 2>/dev/null && pwd || echo .)

warn_stream_conf_drift() {
    # Маршруты SNI обновляет полный прогон скрипта. Хук сертификата привозит новый
    # stream-конфиг в каталог скрипта, и расхождение иначе молча остаётся на узле.
    source_conf="${SCRIPT_DIR}/stream-auto-pick.conf"
    [ -f "$source_conf" ] && [ -f "$STREAM_CONF" ] || return 0
    cmp -s "$source_conf" "$STREAM_CONF" && return 0
    echo "внимание: $STREAM_CONF отличается от $source_conf — перезапустите скрипт без --install-cert" >&2
}

case "${1:-}" in
    --install-cert)
        install_cert "${2:-$CERT_SOURCE_DIR}"
        systemctl try-restart xray
        nginx -t && systemctl reload nginx
        warn_stream_conf_drift
        exit 0
        ;;
    --help|-h)
        sed -n '1,20p' "$0"
        exit 0
        ;;
esac

[ "$(id -u)" = "0" ] || { echo "Запускайте от root" >&2; exit 1; }

backup_nginx
install_cert "$CERT_SOURCE_DIR"
ensure_stream_module
write_stream_conf
ensure_stream_block
move_http_off_443

if ! nginx_ok; then
    restore_nginx
    echo "nginx -t не прошёл, изменения отменены" >&2
    exit 1
fi

restart_services
report
echo "Готово: $SNI:443 ведёт на Xray, остальной HTTPS остался на nginx:$NGINX_HTTPS_BACKEND"
