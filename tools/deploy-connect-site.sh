#!/usr/bin/env bash
# Scoped public-site delivery. Does not run backend/VPN deployment.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
test -z "$(git status --porcelain)" || { echo 'Checkout must be clean' >&2; exit 1; }
backup="/home/deploy/.deploy-backups/connect-site-$(date -u +%Y%m%dT%H%M%SZ)"
conf=/etc/nginx/sites-available/deytt.space
sudo -n mkdir -p "$backup"
targets=(deytt-site.html deytt-tariffs.html deytt-info.html deytt-speed.html deytt-sitemap.xml assets/connect.css download/index.html)
sources=(index.html tariffs/index.html info/index.html speed/index.html sitemap.xml assets/connect.css download/index.html)
for asset in network-atlas-performance-20261012.js dither-performance-20261012.js ferrofluid-performance-20261012.js site-effects-performance-20261012.js performance-20261012.css connect-promo-minimal-20261012.webp home-connect-20261012.js connect-promo-light-home-20261012.webp connect-promo-dark-home-20261012.webp speed-connect-20261012.js connect-promo-light-20261012.webp connect-promo-dark-20261012.webp connect-showcase.js connect-windows-home-light-20261012.webp connect-windows-home-dark-20261012.webp connect-windows-routes-light-20261012.webp connect-windows-routes-dark-20261012.webp connect-android-settings-20261012.webp; do
  targets+=("assets/$asset")
  sources+=("assets/$asset")
done
for target in "${targets[@]}"; do
  if test -f "/var/www/html/$target"; then
    sudo -n mkdir -p "$backup/$(dirname "$target")"
    sudo -n cp -p "/var/www/html/$target" "$backup/$target"
  fi
done
sudo -n cp -p "$conf" "$backup/nginx.conf"
rollback() {
  for target in "${targets[@]}"; do
    if sudo -n test -f "$backup/$target"; then sudo -n cp -p "$backup/$target" "/var/www/html/$target";
    else sudo -n rm -f "/var/www/html/$target"; fi
  done
  sudo -n cp -p "$backup/nginx.conf" "$conf"
  sudo -n nginx -t && sudo -n systemctl reload nginx
}
trap 'rollback; echo "Deployment failed; restored $backup" >&2' ERR
staged=$(mktemp)
python3 - "$conf" "$staged" <<'PY'
import sys
from pathlib import Path
p=Path(sys.argv[1]);s=p.read_text()
if 'location = /download/' not in s:
    anchor='    location = /tariffs {'
    if s.count(anchor)!=1: raise SystemExit('Unexpected nginx route anchor')
    block='    location = /download { return 301 https://$host/download/; }\n\n    location = /download/ {\n        root /var/www/html;\n        try_files /download/index.html =404;\n    }\n\n'
    s=s.replace(anchor,block+anchor,1)
Path(sys.argv[2]).write_text(s)
PY
for i in "${!targets[@]}"; do
  target="/var/www/html/${targets[$i]}"
  sudo -n mkdir -p "$(dirname "$target")"
  sudo -n cp "$repo/public-site/${sources[$i]}" "$target.connect-new"
  sudo -n chmod 644 "$target.connect-new"
  sudo -n mv "$target.connect-new" "$target"
done
sudo -n cp "$staged" "$conf"
rm -f "$staged"
sudo -n nginx -t
sudo -n systemctl reload nginx
sudo -n systemctl is-active --quiet nginx
for route in /assets/network-atlas-performance-20261012.js /assets/site-effects-performance-20261012.js /assets/performance-20261012.css /assets/connect-promo-minimal-20261012.webp /assets/home-connect-20261012.js /assets/connect-promo-light-home-20261012.webp /assets/connect-promo-dark-home-20261012.webp /assets/speed-connect-20261012.js /assets/connect-promo-light-20261012.webp /assets/connect-promo-dark-20261012.webp / /download/ /tariffs/ /info/ /speed/ /tg/ /assets/connect.css?v=20261012f /sitemap.xml /assets/connect-showcase.js?v=20261012f /assets/connect-windows-home-light-20261012.webp /assets/connect-windows-home-dark-20261012.webp /assets/connect-windows-routes-light-20261012.webp /assets/connect-windows-routes-dark-20261012.webp /assets/connect-android-settings-20261012.webp; do
  # Reload is asynchronous: old workers can briefly answer new routes with 404.
  code=000
  for attempt in {1..10}; do
    code=$(curl --max-time 10 -s -o /dev/null -w '%{http_code}' "https://deytt.space$route") || code=000
    if test "$code" = 200; then break; fi
    sleep 1
  done
  echo "$route: HTTP $code"
  test "$code" = 200
done
trap - ERR
echo "Site deployed: $(git rev-parse --short HEAD); backup: $backup"
