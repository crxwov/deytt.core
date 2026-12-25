server {
    listen 80;
    listen [::]:80;
    server_name ${EDGE_DOMAIN} ${EDGE_TROJAN_DOMAIN};

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        return 301 https://$host$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name ${EDGE_DOMAIN} ${EDGE_TROJAN_DOMAIN};

    ssl_certificate /etc/letsencrypt/live/${EDGE_DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${EDGE_DOMAIN}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 1d;
    ssl_session_tickets off;

    location ^~ /api/v2/stream-events {
        # XHTTP appends per-session path data; keep credentials and traffic
        # metadata out of persistent web logs.
        access_log off;
        proxy_pass http://127.0.0.1:20443;
        proxy_hide_header X-Padding;
        proxy_intercept_errors on;
        error_page 400 =404 @deytt_xhttp_not_found;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_request_buffering off;
        # XHTTP keeps a download stream open while uplink activity can be sparse.
        # Five-minute proxy defaults terminate otherwise healthy Happ sessions.
        client_max_body_size 0;
        client_body_timeout 24h;
        proxy_read_timeout 24h;
        proxy_send_timeout 24h;
    }

    location @deytt_xhttp_not_found {
        return 404;
    }

    location = /api/v2/vless-events {
        access_log off;
        proxy_pass http://127.0.0.1:20446;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_read_timeout 24h;
        proxy_send_timeout 24h;
    }

    location = /api/v2/socket-events {
        access_log off;
        proxy_pass http://127.0.0.1:20444;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_buffering off;
        proxy_read_timeout 24h;
        proxy_send_timeout 24h;
    }

    location = /api/v2/ru-de-socket-events {
        access_log off;
        proxy_pass http://127.0.0.1:20445;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_buffering off;
        proxy_read_timeout 24h;
        proxy_send_timeout 24h;
    }

    location = / {
        root /var/www/deytt-transport-cover;
        try_files /index.html =404;
    }

    location / {
        return 404;
    }
}
