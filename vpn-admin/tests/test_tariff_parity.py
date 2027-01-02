"""Копия каталога тарифов в vpn-admin не должна разъезжаться с uebot."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_admin_tariff_catalog_is_byte_identical_to_bot():
    import importlib
    import sys

    shared_root = str(REPO_ROOT)
    if shared_root not in sys.path:
        sys.path.insert(0, shared_root)

    bot_paths = str(REPO_ROOT / "uebot")
    sys.path.insert(0, bot_paths)
    try:
        bot_tariff = importlib.import_module("tariff_catalog")
        bot_awg = importlib.import_module("awg_config")
    finally:
        sys.path.remove(bot_paths)

    from app import awg_config as admin_awg
    from app import tariff_catalog as admin_tariff

    assert admin_tariff is bot_tariff
    assert admin_awg is bot_awg
    assert admin_tariff.__file__ == str(REPO_ROOT / "shared" / "tariff_catalog.py")
    assert admin_awg.__file__ == str(REPO_ROOT / "shared" / "awg_config.py")


def test_miniapp_pricing_matches_bot_amounts(monkeypatch):
    """Цены кабинета обязаны совпадать с ценой, которую подтвердит бот."""
    import os
    import sys

    bot_paths = REPO_ROOT / "uebot"
    monkeypatch.setenv("BOT_TOKEN", "dummy")
    monkeypatch.setenv("ADMIN_TG_ID", "0")
    for key in ("PRICE_START_STARS", "PRICE_PLUS_STARS", "PRICE_PRO_STARS",
                "PRICE_ULTRA_STARS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.syspath_prepend(str(bot_paths))
    try:
        import config as bot_config  # noqa: WPS433
        import importlib
        pricing_mod = bot_paths / "handlers" / "_subscription" / "pricing.py"
        spec = importlib.util.spec_from_file_location("bot_pricing", pricing_mod)
        bot_pricing = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bot_pricing)
    finally:
        sys.path.remove(str(bot_paths))

    from app import miniapp_pricing

    assert miniapp_pricing.TARIFFS == bot_config.TARIFFS
    assert miniapp_pricing.CUSTOM_TARIFFS_BY_DEVICES == bot_config.CUSTOM_TARIFFS_BY_DEVICES

    for code in (
        "start", "plus", "pro", "ultra",
        "custom_3_6", "custom_10_6",
        "custom_add_devices_2_5_45", "custom_add_time_4_6",
    ):
        assert miniapp_pricing.resolve_tariff(code) == bot_pricing._tariff(code), code

    assert miniapp_pricing.resolve_tariff("custom_10_37") is None
    assert miniapp_pricing.resolve_tariff("custom_add_devices_9_31_10") is None
    assert miniapp_pricing.resolve_tariff("nope") is None
    assert os.environ.get("BOT_TOKEN") == "dummy"
