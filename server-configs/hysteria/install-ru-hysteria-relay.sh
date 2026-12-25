#!/bin/sh
set -eu

REPO=${1:-/opt/deyttvpn}
SOURCE_SCRIPT="$REPO/server-configs/hysteria/udp_relay.py"
SOURCE_UNIT="$REPO/server-configs/systemd/deytt-ru-hysteria-relay.service"
TARGET_SCRIPT=/usr/local/lib/deytt/udp_relay.py
TARGET_UNIT=/etc/systemd/system/deytt-ru-hysteria-relay.service
NGINX_RELAY=/etc/nginx/stream.d/ru-hysteria-relay.conf
LEGACY_UNIT=hysteria-server@auto_pick.service
RELAY_UNIT=deytt-ru-hysteria-relay.service
BACKUP=$(mktemp -d /run/deytt-ru-hysteria-relay.XXXXXXXX)

test -f "$SOURCE_SCRIPT"
test -f "$SOURCE_UNIT"
legacy_was_active=0
if systemctl is-active --quiet "$LEGACY_UNIT"; then
    legacy_was_active=1
fi

for target in "$TARGET_SCRIPT" "$TARGET_UNIT" "$NGINX_RELAY"; do
    if test -f "$target"; then
        cp "$target" "$BACKUP/$(basename "$target")"
    fi
done

installed=0
rollback() {
    systemctl stop "$RELAY_UNIT" >/dev/null 2>&1 || true
    rm -f "$TARGET_SCRIPT" "$TARGET_UNIT"
    for target in "$TARGET_SCRIPT" "$TARGET_UNIT" "$NGINX_RELAY"; do
        saved="$BACKUP/$(basename "$target")"
        if test -f "$saved"; then
            cp "$saved" "$target"
        elif test "$target" = "$NGINX_RELAY"; then
            rm -f "$target"
        fi
    done
    systemctl daemon-reload
    nginx -t >/dev/null 2>&1 && systemctl reload nginx >/dev/null 2>&1 || true
    if test "$legacy_was_active" -eq 1; then
        systemctl start "$LEGACY_UNIT"
    fi
}
cleanup() {
    if test "$installed" -eq 0; then
        rollback
    fi
    rm -r "$BACKUP" 2>/dev/null || true
}
trap cleanup EXIT HUP INT TERM

systemctl stop "$RELAY_UNIT" >/dev/null 2>&1 || true
systemctl stop "$LEGACY_UNIT"
install -d -o root -g root -m 0755 /usr/local/lib/deytt
install -o root -g root -m 0755 "$SOURCE_SCRIPT" "$TARGET_SCRIPT"
install -o root -g root -m 0644 "$SOURCE_UNIT" "$TARGET_UNIT"
rm -f "$NGINX_RELAY"
nginx -t
systemctl reload nginx
systemctl daemon-reload
systemctl enable --now "$RELAY_UNIT" >/dev/null
systemctl is-active --quiet "$RELAY_UNIT"
systemctl disable "$LEGACY_UNIT" >/dev/null
installed=1
trap - EXIT HUP INT TERM
rm -r "$BACKUP"

echo "ru_hysteria_relay=active implementation=stateful-udp legacy_auto_pick=disabled"
