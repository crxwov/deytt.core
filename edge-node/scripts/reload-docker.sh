#!/usr/bin/env bash
set -Eeuo pipefail

install_root=/opt/deytt-edge
env_file=${ENV_FILE:-"$install_root/.env"}

docker compose --env-file "$env_file" -f "$install_root/docker-compose.yml" restart \
    nginx hysteria-apple hysteria-yandex hysteria-google

if [ "${1:-}" = --verify-only ]; then
    [ "$(docker compose --env-file "$env_file" -f "$install_root/docker-compose.yml" \
        ps --services --filter status=running | wc -l)" -eq 5 ]
fi
