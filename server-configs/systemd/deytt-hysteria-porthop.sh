#!/bin/sh
# DEYTT: ensure the Hysteria2 UDP port-hopping redirect exists.
# The 20000-50000 UDP range is redirected to the primary Hysteria2 port (8443).
# Ports 28420-28455 are reserved for DE cascade transit and excluded from redirection.
# Idempotent: creates the nat table/chain if missing, skips if rule present.
set -e
NFT=${NFT:-/usr/sbin/nft}
if ! $NFT list chain ip nat PREROUTING >/dev/null 2>&1; then
    $NFT add table ip nat
    $NFT add chain ip nat PREROUTING '{ type nat hook prerouting priority dstnat; policy accept; }'
fi
if ! $NFT list chain ip nat PREROUTING | grep -q '20000'; then
    $NFT add rule ip nat PREROUTING udp dport { 20000-28419, 28456-50000 } counter redirect to :8443
fi
if ! $NFT list chain ip6 nat PREROUTING >/dev/null 2>&1; then
    $NFT add table ip6 nat
    $NFT add chain ip6 nat PREROUTING '{ type nat hook prerouting priority dstnat; policy accept; }'
fi
if ! $NFT list chain ip6 nat PREROUTING | grep -q '20000'; then
    $NFT add rule ip6 nat PREROUTING udp dport { 20000-28419, 28456-50000 } counter redirect to :8443
fi
