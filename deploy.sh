#!/bin/bash
# deploy.sh — Получение кода из Gitea и деплой на сервер
# Запуск: bash deploy.sh
#
# ВАЖНО: Сервис vpn-admin работает из /opt/deyttvpn/vpn-admin/
# Git repo клонируется в /opt/deyttvpn/
# Этот скрипт синхронизирует код между ними
#
# ТРЕБОВАНИЯ:
# - Переменные окружения PG_PASS должны быть установлены в .env файле
# - Никогда не храните пароли в этом скрипте!

set -euo pipefail
umask 077

REPO_DIR="${DEYTT_REPO_DIR:-/opt/deyttvpn}"
SERVICE_DIR="${DEYTT_VPN_ADMIN_SERVICE_DIR:-/opt/deyttvpn/vpn-admin}"
BOT_SERVICE_DIR="${DEYTT_UEBOT_SERVICE_DIR:-/opt/deyttvpn/uebot}"

# Scoped runtime sync for the mobile Telegram-pairing API. Run it after an
# explicit `git pull`; this path avoids unrelated edge and infrastructure work.
if [[ "${1:-}" == "--mobile-pair-after-pull" ]]; then
    before_revision="${2:-}"
    if [[ ! "$before_revision" =~ ^[0-9a-f]{40}$ ]]; then
        echo "❌ Usage: deploy.sh --mobile-pair-after-pull <pre-pull-commit>" >&2
        exit 2
    fi
    if [[ -n "$(git -C "$REPO_DIR" status --porcelain)" ]]; then
        echo "❌ Refusing scoped deploy: Git checkout has local changes" >&2
        exit 1
    fi

    after_revision="$(git -C "$REPO_DIR" rev-parse HEAD)"
    if ! git -C "$REPO_DIR" merge-base --is-ancestor "$before_revision" "$after_revision"; then
        echo "❌ Refusing scoped deploy: supplied commit is not an ancestor of current main" >&2
        exit 1
    fi
    backup_root="$SERVICE_DIR/../.deploy-backups/mobile-pair-${before_revision:0:12}-$(date -u +%Y%m%dT%H%M%SZ)"
    changed_count=0
    umask 077

    while IFS= read -r relative_path; do
        [[ -n "$relative_path" ]] || continue
        if [[ "$relative_path" == vpn-admin/app/*.py ]]; then
            source="$REPO_DIR/$relative_path"
            target="$SERVICE_DIR/${relative_path#vpn-admin/}"
        elif [[ "$relative_path" == uebot/*.py && "$relative_path" != */tests/* ]]; then
            source="$REPO_DIR/$relative_path"
            target="$BOT_SERVICE_DIR/${relative_path#uebot/}"
        elif [[ "$relative_path" == shared/*.py ]]; then
            source="$REPO_DIR/$relative_path"
            target="$(dirname "$SERVICE_DIR")/$relative_path"
            if [[ "$(dirname "$BOT_SERVICE_DIR")" != "$(dirname "$SERVICE_DIR")" ]]; then
                mkdir -p "$(dirname "$(dirname "$BOT_SERVICE_DIR")/$relative_path")"
                if [[ -f "$source" ]]; then
                    cp -p -- "$source" "$(dirname "$BOT_SERVICE_DIR")/$relative_path"
                else
                    rm -f -- "$(dirname "$BOT_SERVICE_DIR")/$relative_path"
                fi
            fi
        elif [[ "$relative_path" == uebot/static/banners/*/*.png ]]; then
            source="$REPO_DIR/$relative_path"
            target="$BOT_SERVICE_DIR/${relative_path#uebot/}"
        else
            continue
        fi

        if [[ -f "$target" ]]; then
            backup="$backup_root/$relative_path"
            mkdir -p "$(dirname "$backup")"
            cp -p -- "$target" "$backup"
        fi

        mkdir -p "$(dirname "$target")"
        if [[ -f "$source" ]]; then
            cp -p -- "$source" "$target"
        else
            rm -f -- "$target"
        fi
        changed_count=$((changed_count + 1))
        echo "✅ Synced $relative_path"
    done < <(git -C "$REPO_DIR" diff --name-only "$before_revision" "$after_revision" -- vpn-admin/app uebot shared)

    if [[ "$changed_count" -eq 0 ]]; then
        echo "ℹ️ No API or bot runtime files changed; no runtime files were touched"
    else
        echo "✅ Synced $changed_count API/bot runtime file(s); backup: $backup_root"
    fi
    echo "ℹ️ Restart vpn-admin.service and uebot.service separately after reviewing this sync"
    exit 0
fi

SERVICE_PYTHON="${VPN_ADMIN_PYTHON:-$(command -v python3)}"

# Загружаем пароль БД из .env файла (никогда не хардкодить!)
ENV_FILE="$SERVICE_DIR/.env"
BOT_ENV_FILE="$BOT_SERVICE_DIR/.env"
if [ ! -f "$ENV_FILE" ]; then
    echo "❌ Ошибка: Файл $ENV_FILE не найден!"
    echo "Создайте .env файл с параметрами подключения к БД"
    exit 1
fi

if [ ! -f "$BOT_ENV_FILE" ]; then
    echo "❌ Ошибка: Файл $BOT_ENV_FILE не найден!"
    echo "Создайте его из uebot/.env.example перед деплоем"
    exit 1
fi

if ! (cd "$SERVICE_DIR" && "$SERVICE_PYTHON" -c 'from app.config import settings' >/dev/null); then
    echo "❌ Python runtime cannot import vpn-admin from $SERVICE_DIR"
    exit 1
fi

# Извлекаем PG_PASS из .env безопасно
PG_PASS=$(grep -E "^PG_PASS=" "$ENV_FILE" | cut -d'=' -f2- | tr -d '"' | tr -d "'")
if [ -z "$PG_PASS" ]; then
    echo "❌ Ошибка: PG_PASS не найден в $ENV_FILE"
    echo "Добавьте строку 'PG_PASS=ваш_пароль' в файл .env"
    exit 1
fi

export PGPASSWORD="$PG_PASS"

echo "=== 1. Pull latest code from Gitea ==="
if [ "${1:-}" != "--after-pull" ]; then
    cd "$REPO_DIR"
    git pull --ff-only origin main
    echo "✅ Code updated in $REPO_DIR"
    # Bash мог загрузить старую версию скрипта до git pull. Продолжаем уже
    # гарантированно из обновлённого файла.
    exec bash "$REPO_DIR/deploy.sh" --after-pull
fi
echo "✅ Running updated deploy script from $REPO_DIR"

echo ""
echo "=== 2. Sync shared and vpn-admin code to service directory ==="
if [ -d "$REPO_DIR/shared" ]; then
    for shared_parent in "$(dirname "$SERVICE_DIR")" "$(dirname "$BOT_SERVICE_DIR")"; do
        mkdir -p "$shared_parent/shared"
        cp -f "$REPO_DIR/shared/"*.py "$shared_parent/shared/"
        chmod 644 "$shared_parent/shared/"*.py 2>/dev/null || true
    done
    echo "✅ shared code synced"
fi
# Копируем только исходные файлы (не venv, не .env!)
for f in main.py requirements.txt; do
    [ -f "$REPO_DIR/vpn-admin/$f" ] && cp "$REPO_DIR/vpn-admin/$f" "$SERVICE_DIR/$f"
done

# Копируем все исходные Python-модули app/, включая вложенные пакеты
while IFS= read -r -d '' f; do
    relative_path="${f#"$REPO_DIR/vpn-admin/app/"}"
    target="$SERVICE_DIR/app/$relative_path"
    mkdir -p "$(dirname "$target")"
    cp "$f" "$target"
done < <(find "$REPO_DIR/vpn-admin/app" -type f -name '*.py' -print0)

# Скрипты синхронизации Xray должны обновляться вместе с приложением.
if [ -d "$REPO_DIR/vpn-admin/app/scripts" ]; then
    mkdir -p "$SERVICE_DIR/app/scripts"
    cp -r "$REPO_DIR/vpn-admin/app/scripts/"*.py "$SERVICE_DIR/app/scripts/"
fi

# Копируем templates и static если есть
[ -d "$REPO_DIR/vpn-admin/templates" ] && cp -r "$REPO_DIR/vpn-admin/templates/"* "$SERVICE_DIR/templates/" 2>/dev/null || true
[ -d "$REPO_DIR/vpn-admin/static" ] && cp -r "$REPO_DIR/vpn-admin/static/"* "$SERVICE_DIR/static/" 2>/dev/null || true
[ -d "$REPO_DIR/vpn-admin/migrations" ] && cp -r "$REPO_DIR/vpn-admin/migrations/"* "$SERVICE_DIR/migrations/" 2>/dev/null || true

# XHTTP требует HTTP/2 на публичном nginx endpoint.
NL_NGINX_CONF="$REPO_DIR/server-configs/nginx/nl-site.conf"
NGINX_MAIN_CONF="$REPO_DIR/server-configs/nginx/nginx.conf.raw"
NGINX_STREAM_CONF="$REPO_DIR/server-configs/nginx/stream-auto-pick.conf"
PUBLIC_SITE_SOURCE="$REPO_DIR/public-site"
if [ -d "$PUBLIC_SITE_SOURCE" ]; then
    sudo -n /bin/cp "$PUBLIC_SITE_SOURCE/index.html" /var/www/html/deytt-site.html
    sudo -n /bin/cp "$PUBLIC_SITE_SOURCE/favicon.svg" /var/www/html/deytt-favicon.svg
    sudo -n /bin/cp "$PUBLIC_SITE_SOURCE/tariffs/index.html" /var/www/html/deytt-tariffs.html
    sudo -n /bin/cp "$PUBLIC_SITE_SOURCE/info/index.html" /var/www/html/deytt-info.html
    sudo -n /bin/cp "$PUBLIC_SITE_SOURCE/speed/index.html" /var/www/html/deytt-speed.html
    sudo -n /bin/cp "$PUBLIC_SITE_SOURCE/assets/portal.css" /var/www/html/deytt-portal.css
    sudo -n /bin/cp "$PUBLIC_SITE_SOURCE/assets/portal.js" /var/www/html/deytt-portal.js
    for public_file in robots.txt sitemap.xml og-cover.png; do
        if [ -f "$PUBLIC_SITE_SOURCE/$public_file" ]; then
            sudo -n /bin/cp "$PUBLIC_SITE_SOURCE/$public_file" "/var/www/html/deytt-$public_file"
        fi
    done
    for public_dir in assets tariffs info speed tg connect download; do
        if [ -d "$PUBLIC_SITE_SOURCE/$public_dir" ]; then
            sudo -n /bin/mkdir -p "/var/www/html/$public_dir"
            sudo -n /bin/cp -r "$PUBLIC_SITE_SOURCE/$public_dir/." "/var/www/html/$public_dir/"
        fi
    done
    echo "✅ Public site updated"
fi

if [ -f "$NL_NGINX_CONF" ] || [ -f "$NGINX_MAIN_CONF" ] || [ -f "$NGINX_STREAM_CONF" ]; then
    NL_NGINX_AVAILABLE="/etc/nginx/sites-available/deytt.space"
    NL_NGINX_ENABLED="/etc/nginx/sites-enabled/deytt.space"
    NGINX_MAIN_TARGET="/etc/nginx/nginx.conf"
    NGINX_STREAM_TARGET="/etc/nginx/stream.d/stream-auto-pick.conf"
    sudo -n /bin/cp "$NL_NGINX_AVAILABLE" "$NL_NGINX_AVAILABLE.pre-deploy"
    if [ -e "$NL_NGINX_ENABLED" ] && [ ! -L "$NL_NGINX_ENABLED" ]; then
        sudo -n /bin/cp "$NL_NGINX_ENABLED" "$NL_NGINX_ENABLED.pre-deploy"
    fi
    if [ -f "$NGINX_MAIN_CONF" ]; then
        sudo -n /bin/cp "$NGINX_MAIN_TARGET" "$NGINX_MAIN_TARGET.pre-deploy"
        sudo -n /usr/bin/install -o root -g root -m 0644 "$NGINX_MAIN_CONF" "$NGINX_MAIN_TARGET"
    fi
    if [ -f "$NGINX_STREAM_CONF" ]; then
        sudo -n /bin/mkdir -p /etc/nginx/stream.d
        sudo -n /bin/cp "$NGINX_STREAM_TARGET" "$NGINX_STREAM_TARGET.pre-deploy" 2>/dev/null || true
        sudo -n /usr/bin/install -o root -g root -m 0644 "$NGINX_STREAM_CONF" "$NGINX_STREAM_TARGET"
    fi
    if [ -f "$NL_NGINX_CONF" ]; then
        sudo -n /bin/cp "$NL_NGINX_CONF" "$NL_NGINX_AVAILABLE"
    fi
    if [ -e "$NL_NGINX_ENABLED" ] && [ ! -L "$NL_NGINX_ENABLED" ]; then
        sudo -n /bin/cp "$NL_NGINX_CONF" "$NL_NGINX_ENABLED"
    fi
    if ! sudo -n /usr/sbin/nginx -t || ! sudo -n /bin/systemctl reload nginx; then
        sudo -n /bin/cp "$NL_NGINX_AVAILABLE.pre-deploy" "$NL_NGINX_AVAILABLE"
        if [ -e "$NL_NGINX_ENABLED.pre-deploy" ]; then
            sudo -n /bin/cp "$NL_NGINX_ENABLED.pre-deploy" "$NL_NGINX_ENABLED"
        fi
        if [ -f "$NGINX_MAIN_TARGET.pre-deploy" ]; then
            sudo -n /bin/cp "$NGINX_MAIN_TARGET.pre-deploy" "$NGINX_MAIN_TARGET"
        fi
        if [ -f "$NGINX_STREAM_TARGET.pre-deploy" ]; then
            sudo -n /bin/cp "$NGINX_STREAM_TARGET.pre-deploy" "$NGINX_STREAM_TARGET"
        fi
        sudo -n /bin/systemctl reload nginx
        echo "❌ nginx config failed; previous config restored"
        exit 1
    fi
    echo "✅ nginx HTTPS/XHTTP and TCP+TLS 443 routing applied"
fi

echo "✅ vpn-admin code synced to $SERVICE_DIR"

echo ""
echo "=== 3.5 Install Xray service unit ==="
XRAY_UNIT_SOURCE="$REPO_DIR/server-configs/systemd/xray.service"
if [ -f "$XRAY_UNIT_SOURCE" ]; then
    sudo -n /usr/bin/install -o root -g root -m 0644 \
        "$XRAY_UNIT_SOURCE" /etc/systemd/system/xray.service
    sudo -n /bin/systemctl daemon-reload
    echo "✅ Xray service unit installed"
fi

for service_unit in vpn-admin.service uebot.service; do
    service_unit_source="$REPO_DIR/server-configs/systemd/$service_unit"
    if [ -f "$service_unit_source" ]; then
        sudo -n /usr/bin/install -o root -g root -m 0644 \
            "$service_unit_source" "/etc/systemd/system/$service_unit"
    fi
done
sudo -n /bin/systemctl daemon-reload
echo "✅ vpn-admin/uebot service units installed"

FIREWALL_SOURCE="$REPO_DIR/server-configs/firewall/deytt-filter.nft"
FIREWALL_TARGET="/etc/nftables.d/deytt-filter.nft"
if [ -f "$FIREWALL_SOURCE" ]; then
    sudo -n /bin/cp "$FIREWALL_TARGET" "$FIREWALL_TARGET.pre-deploy" 2>/dev/null || true
    sudo -n /usr/bin/install -o root -g root -m 0644 \
        "$FIREWALL_SOURCE" "$FIREWALL_TARGET"
    if ! sudo -n /usr/sbin/nft -c -f "$FIREWALL_TARGET" \
        || ! sudo -n /bin/systemctl restart deytt-firewall.service; then
        if [ -f "$FIREWALL_TARGET.pre-deploy" ]; then
            sudo -n /bin/mv "$FIREWALL_TARGET.pre-deploy" "$FIREWALL_TARGET"
            sudo -n /bin/systemctl restart deytt-firewall.service || true
        fi
        echo "❌ Firewall configuration failed; previous config restored"
        exit 1
    fi
    echo "✅ Firewall allows TCP 9443 and was reloaded"
fi

# Сертификат общего endpoint автоподбора выпускается здесь через dns-cloudflare и
# раздаётся edge-узлам deploy-hook'ом certbot: на несколько A-записей HTTP-01 не работает.
CERT_HOOK_SOURCE="$REPO_DIR/server-configs/hysteria/deploy-auto-pick-certificate.sh"
EDGE_PROVISION_SOURCE="$REPO_DIR/server-configs/nginx/provision-auto-pick-edge.sh"
CERT_HOOK_TARGET="/etc/letsencrypt/renewal-hooks/deploy/deytt-hysteria-auto-pick"
if [ -f "$CERT_HOOK_SOURCE" ] && sudo -n /bin/sh -n "$CERT_HOOK_SOURCE"; then
    sudo -n /bin/mkdir -p /etc/letsencrypt/renewal-hooks/deploy /usr/local/lib/deytt /etc/deytt
    if [ -f "$CERT_HOOK_TARGET" ]; then
        sudo -n /bin/cp "$CERT_HOOK_TARGET" "$CERT_HOOK_TARGET.pre-deploy"
    fi
    sudo -n /usr/bin/install -o root -g root -m 0755 "$CERT_HOOK_SOURCE" "$CERT_HOOK_TARGET"
    if [ -f "$EDGE_PROVISION_SOURCE" ]; then
        sudo -n /usr/bin/install -o root -g root -m 0755 \
            "$EDGE_PROVISION_SOURCE" /usr/local/lib/deytt/provision-auto-pick-edge.sh
    fi
    # Хук раздаёт edge'ам и stream-конфиг: скрипт провижининга берёт его из своего
    # каталога, поэтому без этой копии маршруты SNI на краях устарели бы молча.
    if [ -f "$NGINX_STREAM_CONF" ]; then
        sudo -n /usr/bin/install -o root -g root -m 0644 \
            "$NGINX_STREAM_CONF" /usr/local/lib/deytt/stream-auto-pick.conf
    fi
    if [ ! -f /etc/deytt/auto-pick-edges.conf ] \
        && [ -f "$REPO_DIR/server-configs/hysteria/auto-pick-edges.conf.example" ]; then
        sudo -n /usr/bin/install -o root -g root -m 0644 \
            "$REPO_DIR/server-configs/hysteria/auto-pick-edges.conf.example" \
            /etc/deytt/auto-pick-edges.conf
    fi
    echo "✅ Auto-pick certificate hook and edge provisioning script installed"
else
    echo "❌ Auto-pick certificate hook is missing or has a syntax error" >&2
    exit 1
fi

echo ""
echo "=== 4. Sync uebot code to service directory ==="
mkdir -p "$BOT_SERVICE_DIR"
for f in bot.py config.py database.py awg_config.py keyboards.py states.py tariff_catalog.py requirements.txt; do
    [ -f "$REPO_DIR/uebot/$f" ] && cp "$REPO_DIR/uebot/$f" "$BOT_SERVICE_DIR/$f"
done
for dir in _database handlers keyboards locales middlewares payments utils assets static; do
    if [ -d "$REPO_DIR/uebot/$dir" ]; then
        mkdir -p "$BOT_SERVICE_DIR/$dir"
        cp -r "$REPO_DIR/uebot/$dir/"* "$BOT_SERVICE_DIR/$dir/"
    fi
done
echo "✅ uebot code synced to $BOT_SERVICE_DIR"

echo ""
echo "=== 5. Ensure .env permissions ==="
chmod 600 "$SERVICE_DIR/.env"
chmod 600 "$BOT_ENV_FILE"
echo "✅ .env permissions set to 600"

echo ""
echo "=== 5.5 Mini App env sync (кабинет переиспользует настройки бота) ==="
# Значения в лог не пишутся — только имена ключей.
env_get() {
    # || true обязателен: под set -euo pipefail отсутствие ключа (grep rc=1
    # или SIGPIPE от head) убивало весь деплой на молчаливом errexit.
    grep -E "^$2=" "$1" 2>/dev/null | head -1 | cut -d'=' -f2- | tr -d '"' | tr -d "'" || true
}
env_upsert() {
    local file="$1" key="$2" value="$3"
    ENV_FILE_PATH="$file" ENV_KEY="$key" ENV_VALUE="$value" python3 - <<'PY'
import os
path = os.environ["ENV_FILE_PATH"]
key = os.environ["ENV_KEY"]
value = os.environ["ENV_VALUE"]
lines = open(path, encoding="utf-8").read().splitlines(True)
out = []
found = False
prefix = f"{key}="
for line in lines:
    if line.startswith(prefix):
        out.append(f"{key}={value}\n")
        found = True
    else:
        out.append(line)
if not found:
    if out and not out[-1].endswith("\n"):
        out[-1] += "\n"
    out.append(f"{key}={value}\n")
with open(path, "w", encoding="utf-8") as fh:
    fh.writelines(out)
PY
}
for miniapp_key in BOT_TOKEN SUPPORT_GROUP_ID REQUIRED_CHANNEL_ID REQUIRED_CHANNEL_URL; do
    miniapp_value="$(env_get "$BOT_ENV_FILE" "$miniapp_key")"
    if [ -n "$miniapp_value" ]; then
        env_upsert "$ENV_FILE" "$miniapp_key" "$miniapp_value"
        echo "✅ $miniapp_key → admin .env"
    else
        echo "⚠️ $miniapp_key пуст в .env бота — соответствующие функции кабинета деградируют"
    fi
done
while IFS='=' read -r miniapp_key _; do
    case "$miniapp_key" in
        PRICE_*_STARS) env_upsert "$ENV_FILE" "$miniapp_key" "$(env_get "$BOT_ENV_FILE" "$miniapp_key")" ;;
    esac
done < "$BOT_ENV_FILE"
# Общий секрет vpn-admin ↔ callback-сервер бота (127.0.0.1:8091).
MINIAPP_TOKEN="$(env_get "$ENV_FILE" MINIAPP_INTERNAL_TOKEN)"
if [ -z "$MINIAPP_TOKEN" ]; then
    MINIAPP_TOKEN="$(env_get "$BOT_ENV_FILE" MINIAPP_INTERNAL_TOKEN)"
fi
if [ -z "$MINIAPP_TOKEN" ]; then
    MINIAPP_TOKEN="$(openssl rand -hex 32)"
    echo "🔑 MINIAPP_INTERNAL_TOKEN сгенерирован"
fi
env_upsert "$ENV_FILE" MINIAPP_INTERNAL_TOKEN "$MINIAPP_TOKEN"
env_upsert "$BOT_ENV_FILE" MINIAPP_INTERNAL_TOKEN "$MINIAPP_TOKEN"
unset MINIAPP_TOKEN
echo "✅ MINIAPP_INTERNAL_TOKEN синхронизирован в оба .env"

echo ""
echo "=== 6. Check active profiles in DB ==="
psql -h 127.0.0.1 -U vpn_saas -d vpn_db << 'EOSQL'
SELECT id, protocol, name, display_name, port, is_active FROM obfuscation_profiles ORDER BY protocol, id;
EOSQL
echo "✅ Profile state preserved"

echo ""
echo "=== 7. Sync Xray users and listeners ==="
XRAY_SYNC_FAILED=0
if ! (
    cd "$SERVICE_DIR"
    # The sync uses the service Python environment and passwordless sudo only
    # for the root-owned Xray config/restart operations.
    "$SERVICE_PYTHON" app/scripts/sync_xray_clients.py
); then
    # Отказ одной реплики (снят с продажи, недоступен по SSH) не должен мешать
    # проверить пользовательский результат — подписку и все края автоподбора.
    # Код возврата деплоя всё равно будет ошибочным в конце.
    echo "⚠️ Xray synchronization reported a failure" >&2
    XRAY_SYNC_FAILED=1
else
    echo "✅ Xray config synchronized"
fi

echo ""
echo "=== 8. Restart services ==="
restart_service() {
    service_name="$1"
    if sudo -n systemctl restart "$service_name" 2>/dev/null; then
        echo "✅ $service_name restarted via systemctl"
        return
    fi

    main_pid=$(systemctl show "$service_name" -p MainPID --value)
    process_owner=$(ps -o user= -p "$main_pid" 2>/dev/null | tr -d ' ')
    restart_policy=$(systemctl show "$service_name" -p Restart --value)
    if [ -z "$main_pid" ] || [ "$main_pid" = "0" ] || [ "$process_owner" != "$(id -un)" ]; then
        echo "❌ Cannot restart $service_name without sudo: process is not owned by $(id -un)"
        exit 1
    fi
    if [ "$restart_policy" != "always" ]; then
        echo "❌ Cannot restart $service_name safely: Restart=$restart_policy"
        exit 1
    fi

    kill -TERM "$main_pid"
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        sleep 2
        new_pid=$(systemctl show "$service_name" -p MainPID --value)
        if [ "$new_pid" != "0" ] && [ "$new_pid" != "$main_pid" ] && [ "$(systemctl is-active "$service_name" 2>/dev/null || true)" = "active" ]; then
            echo "✅ $service_name restarted by systemd ($main_pid -> $new_pid)"
            return
        fi
    done
    echo "❌ $service_name did not restart in time"
    exit 1
}

restart_service xray
restart_service vpn-admin
restart_service uebot

echo ""
echo "=== 9. Status check ==="
echo "vpn-admin: $(systemctl is-active vpn-admin)"
echo "uebot:     $(systemctl is-active uebot)"
if ss -ltn | grep -q '0\.0\.0\.0:8000'; then
    echo "⚠️ vpn-admin still listens on 0.0.0.0:8000"
    echo "   Install server-configs/systemd/vpn-admin.service with sudo to bind it to 127.0.0.1"
fi

echo ""
echo "=== 10. Quick endpoint test ==="
TOKEN=$(psql -h 127.0.0.1 -U vpn_saas -d vpn_db -t -c "SELECT u.sub_token FROM tg_users u WHERE u.sub_token IS NOT NULL AND u.blocked_at IS NULL AND u.access_type IN ('premium', 'trial') AND u.subscription_device_limit IS NULL AND (u.subscription_expires_at IS NULL OR u.subscription_expires_at > CURRENT_TIMESTAMP) AND EXISTS (SELECT 1 FROM clients c WHERE c.tg_id=u.tg_id AND c.is_active=1) LIMIT 1;" | tr -d ' ')
CURL_OPTS=(-fsS --retry 3 --retry-connrefused --retry-delay 1 --max-time 15)

ready=0
for _ in $(seq 1 30); do
    if curl -fsS --max-time 2 http://127.0.0.1:8000/health >/dev/null; then
        ready=1
        break
    fi
    sleep 1
done
if [ "$ready" -ne 1 ]; then
    echo "❌ vpn-admin did not become ready on localhost:8000"
    exit 1
fi

if [ -n "$TOKEN" ]; then
    # Старые Happ-подписки используют чистые URI.
    HY_RESPONSE=$(printf 'url = "http://localhost:8000/sub/token/%s?format=hysteria"\n' "$TOKEN" | curl "${CURL_OPTS[@]}" -K -)
    if ! printf '%s' "$HY_RESPONSE" | (
        cd "$SERVICE_DIR"
        "$SERVICE_PYTHON" -m app.scripts.verify_happ_subscription
    ); then
        echo "❌ Happ subscription validation failed"
        exit 1
    fi
    AWG=$(printf 'url = "http://localhost:8000/sub/token/%s?format=amneziawg"\n' "$TOKEN" | curl "${CURL_OPTS[@]}" -K - | head -1)
    SB=$(printf 'url = "http://localhost:8000/sub/token/%s?format=singbox"\n' "$TOKEN" | curl "${CURL_OPTS[@]}" -K - | python3 -c "import sys,json;d=json.load(sys.stdin);print(len(d.get('outbounds',[])))" 2>/dev/null || echo error)
    # Проверка что ответ содержит profile-title (новый формат)
    if echo "$HY_RESPONSE" | grep -q "#profile-title"; then
        echo "Hysteria format: ✅ (чистые URI с метаданными)"
    else
        echo "Hysteria format: ⚠️ (проверьте формат ответа)"
    fi
    if echo "$AWG" | grep -q "\[Interface\]"; then
        echo "AmneziaWG: ✅"
    else
        echo "AmneziaWG: ⚠️ invalid or unavailable response"
    fi
    echo "Singbox: $SB outbounds"
else
    echo "⚠️ Не найден активный токен без лимита устройств для безопасной deploy-проверки"
fi

echo ""
echo "=== 11. Check auto-pick TCP+TLS on every advertised address ==="
if ! (
    cd "$SERVICE_DIR"
    "$SERVICE_PYTHON" -m app.scripts.check_auto_pick_edges
); then
    # Подписка отдаёт одно имя с несколькими A-записями: клиент выбирает адрес
    # сам, и битый край превращается в n/a у части пользователей.
    echo "❌ Не все адреса endpoint'а автоподбора отдают TCP+TLS" >&2
    echo "   Провижиньте edge: server-configs/nginx/provision-auto-pick-edge.sh" >&2
    exit 1
fi
echo "✅ Auto-pick endpoint is served by all edges"

if [ "$XRAY_SYNC_FAILED" = "1" ]; then
    echo "❌ Деплой завершён с ошибкой: синхронизация Xray прошла не на все реплики" >&2
    exit 1
fi

echo ""
echo "=== Готово! ==="
