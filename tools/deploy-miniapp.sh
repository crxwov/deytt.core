#!/usr/bin/env bash
# Publish only the Telegram cabinet. Keep previous clients' immutable assets.
set -Eeuo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
test -z "$(git -C "$repo" status --porcelain)" || { echo 'Checkout must be clean' >&2; exit 1; }
site="$repo/public-site"
web_root=${MINIAPP_WEB_ROOT:?Set MINIAPP_WEB_ROOT to the active nginx document root}
[[ "$web_root" = /* && -f "$web_root/tg/index.html" ]]
npm --prefix "$site" ci --no-audit --no-fund
npm --prefix "$site" run build -- --base /tg/
html="$site/dist/tg/index.html"
legacy="$site/tg/legacy.html"
test -s "$html"
mapfile -t assets < <(python3 - "$legacy" <<'PY'
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text()
assets = re.findall(r'\.\./assets/(cabinet[^"?]+\.(?:js|css))', text)
if len(assets) not in (3, 4) or len(set(assets)) != len(assets):
    raise SystemExit('Unexpected cabinet asset manifest')
root = Path(sys.argv[1]).parent.parent / 'assets'
for asset in list(assets):
    if asset.endswith('.css'):
        css = (root / asset).read_text()
        assets.extend(re.findall(r'url\("\./(cabinet[^"/]+\.woff2)"\)', css))
assets.extend(re.findall(r'\.\./assets/(cabinet[^"?]+\.txt)', text))
assets = list(dict.fromkeys(assets))
for asset in assets:
    if '/' in asset or '..' in asset:
        raise SystemExit('Invalid cabinet asset path')
    print(asset)
PY
)
test "${#assets[@]}" -ge 3
test "${#assets[@]}" -le 12
backup="$HOME/.deploy-backups/miniapp-$(date -u +%Y%m%dT%H%M%SZ)"
sudo -n mkdir -p "$backup/tg" "$web_root/tg/assets" "$web_root/assets"
sudo -n cp -p "$web_root/tg/index.html" "$backup/tg/index.html"
rollback() {
  sudo -n cp -p "$backup/tg/index.html" "$web_root/tg/index.html.rollback"
  sudo -n mv "$web_root/tg/index.html.rollback" "$web_root/tg/index.html"
  echo "Cabinet HTML restored from $backup" >&2
}
trap rollback ERR
# Install and verify all assets before switching the entry document.
install_asset() {
  local source=$1 directory=$2 target local_hash remote_hash
  test -f "$source"
  target="$web_root$directory/${source##*/}"
  if sudo -n test -f "$target"; then
    cmp "$source" "$target"
  else
    sudo -n install -m 644 "$source" "$target.new"
    sudo -n mv "$target.new" "$target"
  fi
  local_hash=$(sha256sum "$source" | cut -d' ' -f1)
  remote_hash=$(curl -fsS --max-time 15 "https://deytt.space$directory/${source##*/}" | sha256sum | cut -d' ' -f1)
  if [[ "$local_hash" != "$remote_hash" ]]; then
    echo "Public asset differs: $directory/${source##*/}" >&2
    return 1
  fi
}
for asset in "${assets[@]}"; do
  install_asset "$site/assets/$asset" /assets
done
for asset in "$site"/dist/assets/*; do
  install_asset "$asset" /tg/assets
done
for notice in "$site"/src/assets/cabinet-fonts/*-OFL.txt; do
  install_asset "$notice" /tg/assets
done
sudo -n install -m 644 "$legacy" "$web_root/tg/legacy.html.new"
sudo -n mv "$web_root/tg/legacy.html.new" "$web_root/tg/legacy.html"
local_hash=$(sha256sum "$legacy" | cut -d' ' -f1)
remote_hash=$(curl -fsS --max-time 15 -H 'Cache-Control: no-cache' https://deytt.space/tg/legacy.html | sha256sum | cut -d' ' -f1)
test "$local_hash" = "$remote_hash"
sudo -n install -m 644 "$html" "$web_root/tg/index.html.new"
sudo -n mv "$web_root/tg/index.html.new" "$web_root/tg/index.html"
local_hash=$(sha256sum "$html" | cut -d' ' -f1)
remote_hash=$(curl -fsS --max-time 15 -H 'Cache-Control: no-cache' https://deytt.space/tg/ | sha256sum | cut -d' ' -f1)
test "$local_hash" = "$remote_hash"
sudo -n nginx -t
systemctl is-active --quiet nginx
systemctl is-active --quiet vpn-admin
curl -fsS --max-time 15 https://deytt.space/health > /dev/null
trap - ERR
echo "Cabinet deployed: $(git -C "$repo" rev-parse --short HEAD); backup: $backup"
