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
acl:
  inline:
    - reject(127.0.0.0/8)
    - reject(::1/128)
    - reject(10.0.0.0/8)
    - reject(172.16.0.0/12)
    - reject(192.168.0.0/16)
    - reject(169.254.0.0/16)
    - reject(fc00::/7)
    - reject(fe80::/10)
