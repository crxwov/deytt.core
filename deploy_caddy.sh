#!/bin/bash
set -euo pipefail
trap 'echo "❌ Ошибка в строке $LINENO. Выход."; exit 1' ERR
# Установка и настройка Caddy для автоматического SSL
# Домен: deyttrealy.duckdns.org
# - /admin/* → vpn-admin (localhost:8000) с strip prefix
# - /sub/*, /health, /static/* → vpn-admin (localhost:8000) без strip

set -e

echo "=== Установка Caddy ==="

if ! command -v caddy &> /dev/null; then
    sudo apt update
    sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
    sudo apt update
    sudo apt install -y caddy
    echo "Caddy установлен"
else
    echo "Caddy уже установлен"
fi

echo "=== Настройка Caddyfile ==="
sudo tee /etc/caddy/Caddyfile > /dev/null << 'EOF'
deyttrealy.duckdns.org {
    # Админка на подпути /admin (strip prefix)
    handle_path /admin/* {
        reverse_proxy localhost:8000
    }

    # Подписки, health check, статика — без strip
    handle /sub/* /health /static/* {
        reverse_proxy localhost:8000
    }

    # Корень — редирект на админку
    redir / /admin/ 302

    encode gzip

    log {
        output file /var/log/caddy/access.log
        format json
    }
}
EOF

echo "Caddyfile создан"

echo "=== Перезапуск Caddy ==="
sudo systemctl restart caddy
sudo systemctl enable caddy

sleep 3
if sudo systemctl is-active --quiet caddy; then
    echo "✅ Caddy запущен!"
    echo ""
    echo "Проверка:"
    echo "  Админка: https://deyttrealy.duckdns.org/admin/"
    echo "  Health:  https://deyttrealy.duckdns.org/health"
    curl -sI https://deyttrealy.duckdns.org/health 2>/dev/null | head -5 || echo "(curl не доступен)"
else
    echo "❌ Caddy не запустился"
    sudo journalctl -u caddy --no-pager -n 30
fi