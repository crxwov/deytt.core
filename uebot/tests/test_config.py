"""Тесты фактической конфигурации Telegram-бота."""

import importlib.util
import json
from pathlib import Path

CONFIG_PATH = Path(__file__).parents[1] / "config.py"


def load_config(monkeypatch, **env):
    """Загрузить config.py с изолированным набором переменных окружения."""
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    keys = {
        "BOT_TOKEN", "PG_USER", "PG_PASS", "PG_HOST", "PG_PORT", "PG_DB",
        "SERVER_URL", "HAPP_SUBSCRIPTION_HOST", "RATE_LIMIT_PER_MINUTE", "LOG_LEVEL",
    }
    for key in keys:
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, str(value))

    spec = importlib.util.spec_from_file_location("uebot_test_config", CONFIG_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_database_dsn_encodes_credentials(monkeypatch):
    config = load_config(
        monkeypatch,
        PG_USER="vpn user",
        PG_PASS="p@ss:#/word",
        PG_HOST="db.internal",
        PG_PORT=5544,
        PG_DB="vpn_db",
    )

    assert config.DATABASE_DSN == (
        "postgresql://vpn+user:p%40ss%3A%23%2Fword@db.internal:5544/vpn_db"
    )


def test_server_ip_is_extracted_from_url(monkeypatch):
    config = load_config(
        monkeypatch,
        SERVER_URL="https://vpn.example.com:8443/sub/path",
    )

    assert config.SERVER_IP == "vpn.example.com"


def test_happ_subscription_host_defaults_to_stable_ingress(monkeypatch):
    config = load_config(monkeypatch)

    assert config.HAPP_SUBSCRIPTION_HOST == "deytt.space"


def test_awg_interfaces_expose_only_canonical_new_contours(monkeypatch):
    config = load_config(monkeypatch)

    assert set(config.AWG_INTERFACES) == {51820, 51823}
    assert {item["interface"] for item in config.AWG_INTERFACES.values()} == {
        "awg0", "awg3",
    }
    assert set(config.AWG_LEGACY_INTERFACES) == {51821, 51822}


def test_awg_catalog_supports_remote_hosts_with_shared_udp_port(monkeypatch):
    config = load_config(
        monkeypatch,
        AWG15_SERVERS_JSON=json.dumps([
            {
                "id": "nl", "short_label": "NL", "label": "Нидерланды",
                "host": "awg.deytt.space", "port": 51820,
                "interface": "awg0", "conf": "/etc/awg0.conf",
                "subnet_base": "10.8.0.",
            },
            {
                "id": "de", "short_label": "DE", "label": "Германия",
                "host": "de.deytt.space", "port": 51820,
                "interface": "awg4", "conf": "/etc/awg4.conf",
                "subnet_base": "10.8.4.",
                "ssh_host": "de.deytt.space", "ssh_port": 2200,
                "ssh_user": "root", "ssh_key": "/home/deploy/.ssh/de-awg",
                "known_hosts": "/home/deploy/.ssh/known_hosts",
            },
        ]),
    )

    assert [item["id"] for item in config.AWG15_SERVERS] == ["nl", "de"]
    assert config.AWG15_SERVERS[1]["ssh_port"] == 2200
    assert set(config.AWG_INTERFACES) == {51820, 51823}
    assert config.AWG15_SERVER_ENDPOINTS[51820] == "awg.deytt.space:51820"


def test_tariffs_have_positive_star_prices(monkeypatch):
    config = load_config(monkeypatch)

    assert [(code, tariff["months"]) for code, tariff in config.TARIFFS.items()] == [
        ("start", 1), ("plus", 1), ("pro", 1),
        ("family", 1), ("max", 1), ("ultra", 1),
    ]
    assert all(tariff["stars"] > 0 for tariff in config.TARIFFS.values())


def test_price_catalog_ignores_legacy_stars_environment_overrides(monkeypatch):
    config = load_config(monkeypatch, PRICE_PRO_STARS=777, PRICE_ULTRA_STARS=396)

    assert config.TARIFFS["pro"]["stars"] == 244
    assert config.TARIFFS["ultra"]["stars"] == 951
    assert config.CUSTOM_TARIFFS_BY_DEVICES[5]["stars"] == 244
    assert config.CUSTOM_TARIFFS_BY_DEVICES[30]["stars"] == 951
