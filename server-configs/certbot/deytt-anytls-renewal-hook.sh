#!/bin/sh
set -eu

if [ "${RENEWED_LINEAGE:-}" = /etc/letsencrypt/live/de.deytt.space ]; then
    systemctl try-restart deytt-anytls.service
fi
