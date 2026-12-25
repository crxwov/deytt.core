#!/usr/bin/env bash
# Publish the shared account UI without replacing public marketing documents.
set -Eeuo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
web_root=${MINIAPP_WEB_ROOT:?Set the active document root}
nginx_config=${CABINET_NGINX_CONFIG:?Set the active website nginx configuration}
test -f "$web_root/tg/index.html"
sudo -n test -f "$nginx_config"
backup="$HOME/.deploy-backups/cabinet-$(date -u +%Y%m%dT%H%M%SZ)"
sudo -n mkdir -p "$backup"
sudo -n cp -p "$web_root/tg/index.html" "$backup/telegram.html"
sudo -n cp -p "$nginx_config" "$backup/nginx.conf"
if sudo -n test -f "$web_root/deytt-cabinet.html"; then
  sudo -n cp -p "$web_root/deytt-cabinet.html" "$backup/cabinet.html"
fi
declare -A public_hashes
for page in / /connect /tariffs /faq /network; do
  public_hashes[$page]=$(curl -fsS --max-time 15 "https://deytt.space$page" | sha256sum | cut -d' ' -f1)
done
rollback() {
  sudo -n cp -p "$backup/telegram.html" "$web_root/tg/index.html"
  if sudo -n test -f "$backup/cabinet.html"; then
    sudo -n cp -p "$backup/cabinet.html" "$web_root/deytt-cabinet.html"
  fi
  sudo -n cp -p "$backup/nginx.conf" "$nginx_config"
  sudo -n nginx -t && sudo -n systemctl reload nginx
  echo "Account deployment rolled back; backup: $backup" >&2
}
trap rollback ERR
bash "$repo/tools/deploy-miniapp.sh"
sudo -n install -m 644 "$repo/public-site/dist/index.html" "$web_root/deytt-cabinet.html.new"
sudo -n mv "$web_root/deytt-cabinet.html.new" "$web_root/deytt-cabinet.html"
sudo -n python3 - "$nginx_config" <<'PY'
import re, sys
from pathlib import Path
p = Path(sys.argv[1])
text = p.read_text()
text, count = re.subn(
    r'(location = /cabinet/? \{[^}]*?try_files )/(?:deytt-site|deytt-cabinet)\.html',
    r'\1/deytt-cabinet.html', text)
if count != 2:
    raise SystemExit('Expected exactly two account routes')
p.write_text(text)
PY
sudo -n nginx -t
sudo -n systemctl reload nginx
expected=$(sha256sum "$repo/public-site/dist/index.html" | cut -d' ' -f1)
for attempt in {1..10}; do
  ready=true
  for page in /cabinet /cabinet/; do
    actual=$(curl -fsS --max-time 15 "https://deytt.space$page" | sha256sum | cut -d' ' -f1)
    if [[ "$actual" != "$expected" ]]; then ready=false; fi
  done
  if $ready; then break; fi
  sleep 1
done
if ! $ready; then
  echo "Account routes did not serve the expected revision after nginx reload" >&2
  false
fi
for page in "${!public_hashes[@]}"; do
  actual=$(curl -fsS --max-time 15 "https://deytt.space$page" | sha256sum | cut -d' ' -f1)
  test "$actual" = "${public_hashes[$page]}"
done
curl -fsS --max-time 15 https://deytt.space/health >/dev/null
trap - ERR
echo "Shared account UI deployed; public documents verified; backup: $backup"
