from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_nginx_access_log_omits_query_string():
    config = (ROOT / "server-configs/nginx/nginx.conf.raw").read_text(encoding="utf-8")
    log_format = config.split("log_format main", 1)[1].split(";", 1)[0]

    assert '"$request"' not in log_format
    assert "$uri" in log_format
    assert "$http_referer" not in log_format


def test_first_party_session_fetches_do_not_put_tokens_in_query_strings():
    app = (ROOT / "public-site/src/App.jsx").read_text(encoding="utf-8")
    cabinet = (ROOT / "public-site/src/components/CabinetConsole.jsx").read_text(encoding="utf-8")
    auth_modal = (ROOT / "public-site/src/components/AuthModal.jsx").read_text(encoding="utf-8")
    session = (ROOT / "vpn-admin/app/routers/tg/session.py").read_text(encoding="utf-8")

    assert "/api/tg/me?token=" not in app
    assert "/api/tg/keys?token=" not in app
    assert "/api/tg/traffic?token=" not in cabinet
    assert "avatar?token=${encodeURIComponent" not in app + cabinet + auth_modal
    assert 'request.query_params.get("token"' not in session
    assert "fetch('/api/tg/me/avatar'," in cabinet
    assert "'X-TG-App-Token': token" in cabinet
    assert "/api/tg/me/avatar?t=" not in app + cabinet + auth_modal


def test_nl_site_nginx_fixes_download_route_and_deduplicates_headers():
    config = (ROOT / "server-configs/nginx/nl-site.conf").read_text(encoding="utf-8")

    assert "location = /download/" in config
    download_block = config.split("location = /download/", 1)[1].split("}", 1)[0]
    assert "try_files /deytt-site.html =404;" in download_block

    for header in (
        "Strict-Transport-Security",
        "X-Frame-Options",
        "X-Content-Type-Options",
        "Referrer-Policy",
        "Permissions-Policy",
        "Content-Security-Policy",
    ):
        assert f"proxy_hide_header {header};" in config

    admin_block = config.split("location /admin/", 1)[1].split("}", 1)[0]
    assert "add_header Content-Security-Policy" in admin_block
    assert "script-src 'self';" in admin_block
    assert "'unsafe-inline'" not in admin_block.split("script-src", 1)[1].split(";", 1)[0]


def test_nl_site_nginx_overwrites_xff_and_rate_limits_admin_login():
    config = (ROOT / "server-configs/nginx/nl-site.conf").read_text(encoding="utf-8")
    deytt_server = config.split("server_name deytt.space", 1)[1].split("\nserver {", 1)[0]

    assert "$proxy_add_x_forwarded_for" not in deytt_server
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in deytt_server
    assert "location = /admin/login" in deytt_server
    login_block = deytt_server.split("location = /admin/login", 1)[1].split("}", 1)[0]
    assert "limit_req zone=admin_login_req" in login_block
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in login_block


def test_nginx_proxy_protocol_and_decoy_headers():
    stream_conf = (ROOT / "server-configs/nginx/stream-auto-pick.conf").read_text(encoding="utf-8")
    realip_conf = (ROOT / "server-configs/nginx/realip-proxy-protocol.conf").read_text(encoding="utf-8")
    nl_conf = (ROOT / "server-configs/nginx/nl-site.conf").read_text(encoding="utf-8")
    de_conf = (ROOT / "server-configs/nginx/de-xhttp.conf").read_text(encoding="utf-8")
    nginx_raw = (ROOT / "server-configs/nginx/nginx.conf.raw").read_text(encoding="utf-8")

    assert "proxy_protocol on;" in stream_conf
    assert "set_real_ip_from 127.0.0.1;" in realip_conf
    assert "real_ip_header proxy_protocol;" in realip_conf
    assert "listen 127.0.0.1:10443 ssl proxy_protocol;" in nl_conf
    assert "$proxy_add_x_forwarded_for" not in nl_conf
    assert "listen 127.0.0.1:10443 ssl http2 proxy_protocol;" in de_conf
    assert "$proxy_add_x_forwarded_for" not in de_conf
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in nginx_raw


def test_vpn_configs_disable_activity_and_ip_logging():
    import json

    nginx_raw = (ROOT / "server-configs/nginx/nginx.conf.raw").read_text(encoding="utf-8")
    stream_conf = (ROOT / "server-configs/nginx/stream-auto-pick.conf").read_text(encoding="utf-8")
    de_conf = (ROOT / "server-configs/nginx/de-xhttp.conf").read_text(encoding="utf-8")
    site_raw = (ROOT / "server-configs/nginx/site.conf.raw").read_text(encoding="utf-8")
    auto_pick_sh = (ROOT / "server-configs/nginx/provision-auto-pick-edge.sh").read_text(encoding="utf-8")
    regional_sh = (ROOT / "server-configs/nginx/provision-regional-reality-edge.sh").read_text(encoding="utf-8")

    assert "access_log off;" in nginx_raw
    assert "/var/log/nginx/access.log" not in nginx_raw
    assert "access_log off;" in stream_conf
    assert "deytt-stream.log" not in stream_conf
    assert "deytt-stream.log" not in auto_pick_sh
    assert "deytt-stream.log" not in regional_sh
    assert de_conf.count("access_log off;") >= 6
    assert site_raw.count("access_log off;") >= 2

    for xray_path in ("edge-node/templates/xray.json", "server-configs/xray/config.json.raw"):
        log_cfg = json.loads((ROOT / xray_path).read_text(encoding="utf-8"))["log"]
        assert log_cfg["access"] == "none"
        assert log_cfg["loglevel"] == "error"

    lte_py = (ROOT / "server-configs/xray/personal_lte.py").read_text(encoding="utf-8")
    assert '"access": "none", "loglevel": "error"' in lte_py

    tracker_py = (ROOT / "vpn-admin/app/usage_tracker.py").read_text(encoding="utf-8")
    assert "INSERT INTO client_ip_history" not in tracker_py
    assert "FROM client_ip_history" not in tracker_py
