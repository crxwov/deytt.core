"""Ensure Happ's routing files have a reachable, cached delivery path."""

from pathlib import Path


ROOT = Path(__file__).parents[2]


def test_nginx_has_capacity_and_stale_cached_geo_endpoints():
    main = (ROOT / "server-configs/nginx/nginx.conf.raw").read_text()
    site = (ROOT / "server-configs/nginx/nl-site.conf").read_text()

    assert "worker_connections 16384;" in main
    assert "proxy_cache_path /var/cache/nginx/deytt-geo" in main
    for filename in ("geoip.dat", "geosite.dat"):
        assert f"location = /geo/{filename}" in site
        assert f"@release/{filename}" in site
    assert "proxy_cache_use_stale error timeout updating" in site
    assert "proxy_cache_lock on;" in site
