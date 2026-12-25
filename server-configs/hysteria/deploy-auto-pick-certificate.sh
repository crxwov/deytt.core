#!/bin/sh
# Certbot deploy-hook: обновляет сертификат общего endpoint автоподбора
# на центральном узле и на всех edge-узлах с тем же SNI.
set -eu

: "${RENEWED_LINEAGE:?certbot must provide RENEWED_LINEAGE}"

# This is a global Certbot hook: unrelated renewals must never replace the
# shared auto-pick certificate or restart its services.
AUTO_PICK_LINEAGE="${AUTO_PICK_LINEAGE:-/etc/letsencrypt/live/auto.deytt.space}"
if [ "$(readlink -f "$RENEWED_LINEAGE")" != "$(readlink -f "$AUTO_PICK_LINEAGE")" ]; then
    exit 0
fi
# x509 -checkhost prints a mismatch but still exits zero on OpenSSL 3.
openssl x509 -in "$RENEWED_LINEAGE/fullchain.pem" -noout \
    -checkhost auto.deytt.space \
    | grep -Fxq 'Hostname auto.deytt.space does match certificate'
openssl x509 -in "$RENEWED_LINEAGE/fullchain.pem" -noout \
    -checkend 86400 >/dev/null

# Validate the pair before overwriting either live file. Only public keys are
# written to the temporary directory; private key permissions stay unchanged.
umask 077
validation_dir=$(mktemp -d)
trap 'rm -rf "$validation_dir"' EXIT HUP INT TERM
openssl x509 -in "$RENEWED_LINEAGE/fullchain.pem" -pubkey -noout \
    > "$validation_dir/cert.pub"
openssl pkey -in "$RENEWED_LINEAGE/privkey.pem" -pubout \
    > "$validation_dir/key.pub"
cmp -s "$validation_dir/cert.pub" "$validation_dir/key.pub"

install -o root -g hysteria -m 0640 \
    "$RENEWED_LINEAGE/fullchain.pem" \
    /etc/hysteria/auto-pick-fullchain.pem
install -o root -g hysteria -m 0640 \
    "$RENEWED_LINEAGE/privkey.pem" \
    /etc/hysteria/auto-pick-privkey.pem

systemctl try-restart hysteria-server@auto_pick.service
systemctl try-restart xray.service
nginx -t
systemctl reload nginx

# auto.deytt.space обслуживается несколькими A-записями, поэтому HTTP-01 на edge
# неразрешим: сертификат выпускается центрально через dns-cloudflare и
# раздаётся узлам этим хуком.
AUTO_PICK_EDGES_CONF="${AUTO_PICK_EDGES_CONF:-/etc/deytt/auto-pick-edges.conf}"
EDGE_PROVISION_SCRIPT="${EDGE_PROVISION_SCRIPT:-/usr/local/lib/deytt/provision-auto-pick-edge.sh}"
# Хук выполняется от root, а host key узлов закреплены в known_hosts сервисного
# пользователя синхронизации — переиспользуем их вместо отключения проверки.
EDGE_KNOWN_HOSTS="${EDGE_KNOWN_HOSTS:-/home/deploy/.ssh/known_hosts}"
EDGE_SSH_OPTIONS="-o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$EDGE_KNOWN_HOSTS"

push_edge_certificate() {
    host=$1
    user=$2
    port=$3
    key=$4
    remote_dir=$(timeout 30 ssh $EDGE_SSH_OPTIONS -i "$key" -p "$port" "$user@$host" \
        'umask 077; mktemp -d' 2>/dev/null) || return 1
    [ -n "$remote_dir" ] || return 1
    timeout 60 scp -q $EDGE_SSH_OPTIONS -i "$key" -P "$port" \
        "$RENEWED_LINEAGE/fullchain.pem" "$RENEWED_LINEAGE/privkey.pem" \
        "$host:$remote_dir/" || return 1
    # Скрипт провижининга обновляем всегда: иначе узел остаётся со старой
    # версией логики, а сертификат приходит новый.
    timeout 60 ssh $EDGE_SSH_OPTIONS -i "$key" -p "$port" "$user@$host" \
        "mkdir -p \$(dirname $EDGE_PROVISION_SCRIPT)" || return 1
    timeout 60 scp -q $EDGE_SSH_OPTIONS -i "$key" -P "$port" \
        "$EDGE_PROVISION_SCRIPT" "$host:$EDGE_PROVISION_SCRIPT" || return 1
    # Stream-конфиг кладём рядом со скриптом: полный прогон на узле берёт маршруты
    # SNI оттуда, а --install-cert сообщит о расхождении, если он устарел.
    edge_lib_dir=$(dirname "$EDGE_PROVISION_SCRIPT")
    if [ -f "$edge_lib_dir/stream-auto-pick.conf" ]; then
        timeout 60 scp -q $EDGE_SSH_OPTIONS -i "$key" -P "$port" \
            "$edge_lib_dir/stream-auto-pick.conf" "$host:$edge_lib_dir/stream-auto-pick.conf" || return 1
    fi
    timeout 120 ssh $EDGE_SSH_OPTIONS -i "$key" -p "$port" "$user@$host" \
        "sh $EDGE_PROVISION_SCRIPT --install-cert $remote_dir"
    status=$?
    timeout 30 ssh $EDGE_SSH_OPTIONS -i "$key" -p "$port" "$user@$host" \
        "rm -rf $remote_dir" 2>/dev/null || true
    return $status
}

if [ -f "$AUTO_PICK_EDGES_CONF" ]; then
    while read -r host user port key rest; do
        case "${host:-}" in ''|\#*) continue ;; esac
        [ -n "${user:-}" ] || user=root
        [ -n "${port:-}" ] || port=22
        if [ -z "${key:-}" ]; then
            echo "auto-pick certificate: $host пропущен — не указан ssh-ключ" >&2
            continue
        fi
        if push_edge_certificate "$host" "$user" "$port" "$key"; then
            echo "auto-pick certificate: $host обновлён"
        else
            # Ошибка edge не должна ломать продление центрального сертификата.
            echo "auto-pick certificate: $host НЕ обновлён, проверьте вручную" >&2
        fi
    done < "$AUTO_PICK_EDGES_CONF"
fi

exit 0
