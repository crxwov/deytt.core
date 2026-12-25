#!/usr/bin/env bash
set -Eeuo pipefail

source "$(dirname "$0")/common.sh"
load_env

mode=${1:-native}
failures=0

docker_services_running() {
    [ "$(docker compose --env-file "$ENV_FILE" -f "$EDGE_ROOT/docker-compose.yml" \
        ps --services --filter status=running | wc -l)" -eq 5 ]
}

certificate_matches() {
    openssl s_client -connect "$EDGE_DOMAIN:443" -servername "$EDGE_DOMAIN" \
        </dev/null 2>/dev/null | openssl x509 -noout -checkhost "$EDGE_DOMAIN"
}

check() {
    local description=$1
    shift
    if "$@"; then
        echo "OK: $description"
    else
        echo "FAIL: $description" >&2
        failures=$((failures + 1))
    fi
}

if [ "$mode" = native ]; then
    check "nginx активен" systemctl is-active --quiet nginx
    check "Xray активен" systemctl is-active --quiet xray
    for profile in apple_proxy yandex_proxy google_proxy; do
        check "Hysteria $profile активна" \
            systemctl is-active --quiet "hysteria-server@$profile.service"
    done
elif [ "$mode" = docker ]; then
    check "все пять контейнеров запущены" docker_services_running
else
    die "режим должен быть native или docker"
fi

check "HTTPS отвечает" curl -sS --max-time 10 -o /dev/null "https://$EDGE_DOMAIN/"
check "сертификат подходит домену" certificate_matches

if [ "$failures" -ne 0 ]; then
    die "не пройдено проверок: $failures"
fi

echo "Все локальные проверки пройдены. Полный тест трафика выполните из Happ."
