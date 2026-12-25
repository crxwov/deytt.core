listen: :${HY_PORT}
${OBFS_CONFIG}tls:
  cert: /etc/letsencrypt/live/${EDGE_DOMAIN}/fullchain.pem
  key: /etc/letsencrypt/live/${EDGE_DOMAIN}/privkey.pem
  sniGuard: strict
auth:
  type: http
  http:
    url: ${AUTH_URL}
masquerade:
  type: file
  file:
    dir: /var/www/deytt-transport-cover
trafficStats:
  listen: 127.0.0.1:${STATS_PORT}
