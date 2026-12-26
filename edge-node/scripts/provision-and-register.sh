#!/usr/bin/env bash
set -Eeuo pipefail

edge_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
project_root=$(cd "$edge_root/.." && pwd)
vpn_admin_root="$project_root/vpn-admin"

die() {
    echo "ERROR: $*" >&2
    exit 1
}

valid_host() {
    [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9.-]{0,253}$ ]]
}

single_line() {
    [[ "$1" != *$'\n'* && "$1" != *$'\r'* ]]
}

usage() {
    cat <<'EOF'
Использование:
  sudo ./edge-node/scripts/provision-and-register.sh \
    --label '🇩🇪' --domain de.example.com --edge-host de.example.com \
    --auth-url https://vpn.example.com/api/hysteria-auth \
    --ssh-key /home/vpn/.ssh/de_sync [--known-hosts /home/vpn/.ssh/known_hosts-edge] \
    [--env-file /path/to/live/vpn-admin/.env] \
    [--python /path/to/vpn-admin-python] [--le-email admin@example.com] [--mode docker|native] [--no-sync]
EOF
}

label=""
domain=""
edge_host=""
auth_url=""
le_email=""
ssh_key=""
known_hosts=""
edge_user=root
ssh_port=22
service=vpn-admin
deployment_mode=docker
no_sync=false
python_bin="$vpn_admin_root/venv/bin/python"
registration_env_file="$vpn_admin_root/.env"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --label) label=${2:?}; shift 2 ;;
        --domain) domain=${2:?}; shift 2 ;;
        --edge-host) edge_host=${2:?}; shift 2 ;;
        --auth-url) auth_url=${2:?}; shift 2 ;;
        --le-email) le_email=${2:?}; shift 2 ;;
        --ssh-key) ssh_key=${2:?}; shift 2 ;;
        --known-hosts) known_hosts=${2:?}; shift 2 ;;
        --no-sync) no_sync=true; shift ;;
        --env-file) registration_env_file=${2:?}; shift 2 ;;
        --edge-user) edge_user=${2:?}; shift 2 ;;
        --ssh-port) ssh_port=${2:?}; shift 2 ;;
        --service) service=${2:?}; shift 2 ;;
        --mode) deployment_mode=${2:?}; shift 2 ;;
        --python) python_bin=${2:?}; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) die "неизвестный параметр: $1" ;;
    esac
done

[ "$(id -u)" -eq 0 ] || die "запустите скрипт через sudo на центральном сервере"
[ -n "$label" ] && [ -n "$domain" ] && [ -n "$edge_host" ] || die "нужны --label, --domain и --edge-host"
[ -n "$auth_url" ] && [ -n "$ssh_key" ] || die "нужны --auth-url и --ssh-key"
[ "$deployment_mode" = docker ] || [ "$deployment_mode" = native ] || die "--mode должен быть docker или native"
[ "$edge_user" = root ] || [[ "$edge_user" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "--edge-user содержит недопустимое имя"
[ -f "$ssh_key" ] || die "SSH-ключ не найден"
[ -z "$known_hosts" ] || { [[ "$known_hosts" = /* ]] && [ -f "$known_hosts" ]; } || die "--known-hosts должен быть существующим абсолютным файлом"
[ -x "$python_bin" ] || die "Python окружения vpn-admin не найден: $python_bin"
[ -f "$registration_env_file" ] || die "runtime .env vpn-admin не найден: $registration_env_file"
"$python_bin" -c 'import dotenv' >/dev/null 2>&1 || die "Python не может импортировать python-dotenv"
valid_host "$domain" || die "--domain содержит недопустимое имя"
valid_host "$edge_host" || die "--edge-host содержит недопустимое имя"
single_line "$auth_url" && single_line "$le_email" || die "--auth-url и --le-email должны быть одной строкой"

case "$ssh_port" in
    *[!0-9]*|'') die "--ssh-port должен быть числом" ;;
esac
[ "$ssh_port" -ge 1 ] && [ "$ssh_port" -le 65535 ] || die "--ssh-port должен быть в диапазоне 1..65535"

ssh_options=(
    -o BatchMode=yes
    -o StrictHostKeyChecking=yes
    -o ConnectTimeout=10
    -i "$ssh_key"
    -p "$ssh_port"
)
scp_options=(
    -o BatchMode=yes
    -o StrictHostKeyChecking=yes
    -o ConnectTimeout=10
    -i "$ssh_key"
    -P "$ssh_port"
)
if [ -n "$known_hosts" ]; then
    ssh_options+=(-o "UserKnownHostsFile=$known_hosts")
    scp_options+=(-o "UserKnownHostsFile=$known_hosts")
fi
target="$edge_user@$edge_host"

# Не принимаем неизвестный host key автоматически: сначала оператор должен
# сверить fingerprint нового сервера и добавить его в known_hosts.
ssh "${ssh_options[@]}" "$target" true || die "SSH к edge-узлу не подтверждён"

temporary_env=$(mktemp)
bootstrap_archive=$(mktemp)
trap 'rm -f "$temporary_env" "$bootstrap_archive"' EXIT
umask 077
{
    printf 'EDGE_DOMAIN=%s\n' "$domain"
    printf 'AUTH_URL=%s\n' "$auth_url"
    printf 'LE_EMAIL=%s\n' "$le_email"
    printf 'SSH_PORT=%s\n' "$ssh_port"
    sed -n '/^XRAY_VERSION=/p;/^HYSTERIA_VERSION=/p;/^XRAY_IMAGE=/p;/^HYSTERIA_IMAGE=/p;/^NGINX_IMAGE=/p' \
        "$edge_root/.env.example"
} > "$temporary_env"

tar --exclude='edge-node/generated' -czf "$bootstrap_archive" -C "$project_root" \
    edge-node vpn-admin/app/scripts/xray_config_guard.py
remote_stage=$(ssh "${ssh_options[@]}" "$target" "umask 077 && mktemp -d /tmp/deytt-edge.XXXXXXXXXX")
[ -n "$remote_stage" ] || { echo "failed to create remote stage dir" >&2; exit 1; }
[[ "$remote_stage" =~ ^/tmp/deytt-edge\.[A-Za-z0-9]{10}$ ]] || { echo "unexpected remote stage dir" >&2; exit 1; }
scp "${scp_options[@]}" "$bootstrap_archive" "$target:$remote_stage/deytt-edge-bootstrap.tar.gz"
scp "${scp_options[@]}" "$temporary_env" "$target:$remote_stage/deytt-edge.env"
if [ "$edge_user" = root ]; then
    ssh "${ssh_options[@]}" "$target" \
        "install -d -m 0755 /opt/deytt-edge-bootstrap && tar --no-same-owner --no-same-permissions -xzf '$remote_stage/deytt-edge-bootstrap.tar.gz' -C /opt/deytt-edge-bootstrap && install -m 0600 '$remote_stage/deytt-edge.env' /opt/deytt-edge-bootstrap/edge-node/.env && rm -rf '$remote_stage' && cd /opt/deytt-edge-bootstrap/edge-node && ./scripts/install-${deployment_mode}.sh"
else
    ssh -tt "${ssh_options[@]}" "$target" \
        "sudo install -d -m 0755 /opt/deytt-edge-bootstrap && sudo tar --no-same-owner --no-same-permissions -xzf '$remote_stage/deytt-edge-bootstrap.tar.gz' -C /opt/deytt-edge-bootstrap && sudo install -m 0600 '$remote_stage/deytt-edge.env' /opt/deytt-edge-bootstrap/edge-node/.env && rm -rf '$remote_stage' && cd /opt/deytt-edge-bootstrap/edge-node && sudo ./scripts/install-${deployment_mode}.sh"
fi

cd "$vpn_admin_root"
registration_args=(
    --label "$label"
    --domain "$domain"
    --trojan-host "$domain"
    --ssh-host "$edge_host"
    --ssh-user "$edge_user"
    --ssh-port "$ssh_port"
    --ssh-key "$ssh_key"
    --env-file "$registration_env_file"
    --xray-mode "$deployment_mode"
    --service "$service"
)
if [ -n "$known_hosts" ]; then
    registration_args+=(--known-hosts "$known_hosts")
fi
if [ "$no_sync" = true ]; then
    registration_args+=(--no-sync)
fi
"$python_bin" app/scripts/register_edge_node.py "${registration_args[@]}"

echo "Edge-узел установлен, зарегистрирован и добавлен во все Happ-подписки."
