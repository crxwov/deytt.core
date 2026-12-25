#!/usr/bin/env bash
set -Eeuo pipefail

install_root=/opt/deytt-edge
docker compose --env-file "$install_root/.env" -f "$install_root/docker-compose.yml" up -d nginx
