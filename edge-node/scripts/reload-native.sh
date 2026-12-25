#!/usr/bin/env bash
set -Eeuo pipefail

systemctl restart nginx
for profile in apple_proxy yandex_proxy google_proxy; do
    systemctl restart "hysteria-server@$profile.service"
done
