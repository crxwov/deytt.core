import re
from pathlib import Path

import pytest


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
XHTTP_CONFIGS = (
    "edge-node/templates/nginx.conf.tpl",
    "server-configs/nginx/de-xhttp.conf",
    "server-configs/nginx/fi-edge.conf",
    "server-configs/nginx/nl-site.conf",
)


def _xhttp_locations(text: str) -> list[str]:
    return re.findall(
        r"^    location (?:[=^~]+ )?/api/v2/stream-events/? \{(.*?)^    \}",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )


@pytest.mark.parametrize(
    "relative_path", (*XHTTP_CONFIGS, "server-configs/nginx/site.conf.raw")
)
def test_xhttp_padding_is_hidden_at_the_http_proxy(relative_path: str) -> None:
    text = (REPOSITORY_ROOT / relative_path).read_text(encoding="utf-8")
    locations = _xhttp_locations(text)

    assert locations, f"XHTTP location is missing from {relative_path}"
    assert all("proxy_hide_header X-Padding;" in location for location in locations)
    assert all("proxy_intercept_errors on;" in location for location in locations)
    assert all(
        "error_page 400 =404 @deytt_xhttp_not_found;" in location for location in locations
    )
    assert "location @deytt_xhttp_not_found {\n        return 404;" in text


def test_personal_lte_xhttp_padding_is_hidden() -> None:
    snippet = REPOSITORY_ROOT / "server-configs/nginx/de-personal-lte.conf"
    text = snippet.read_text(encoding="utf-8")
    assert "proxy_hide_header X-Padding;" in text
    assert "proxy_intercept_errors on;" in text
    assert "error_page 400 =404 @deytt_lte_not_found;" in text
    assert "location @deytt_lte_not_found {\n    return 404;" in text


def test_nl_relay_hostname_supports_xhttp() -> None:
    config = REPOSITORY_ROOT / "server-configs/nginx/nl-site.conf"
    text = config.read_text(encoding="utf-8")
    servers = re.findall(r"^server \{.*?^\}", text, flags=re.MULTILINE | re.DOTALL)
    (relay,) = [
        server for server in servers
        if "server_name tr-nl.deytt.space;" in server and "ssl_certificate " in server
    ]
    (location,) = _xhttp_locations(relay)
    assert "proxy_pass http://127.0.0.1:20443;" in location


@pytest.mark.parametrize("relative_path", XHTTP_CONFIGS)
def test_xhttp_proxy_lifetime_exceeds_five_minutes(relative_path: str) -> None:
    text = (REPOSITORY_ROOT / relative_path).read_text(encoding="utf-8")
    locations = _xhttp_locations(text)

    assert locations, f"XHTTP location is missing from {relative_path}"
    for location in locations:
        assert "client_max_body_size 0;" in location
        assert "client_body_timeout 24h;" in location
        assert "proxy_read_timeout 24h;" in location
        assert "proxy_send_timeout 24h;" in location
        assert "300s" not in location


@pytest.mark.parametrize("relative_path", XHTTP_CONFIGS)
def test_vless_websocket_fallback_is_proxied(relative_path: str) -> None:
    text = (REPOSITORY_ROOT / relative_path).read_text(encoding="utf-8")

    assert "location = /api/v2/vless-events {" in text
    assert "proxy_pass http://127.0.0.1:20446;" in text
    assert 'proxy_set_header Connection "upgrade";' in text
