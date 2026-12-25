"""Проверки текстов нового коммерческого сценария."""

from string import Formatter

from locales import t
from locales._catalogs import TRANSLATIONS


def test_subscription_status_is_localized_for_all_supported_languages():
    for lang in ("ru", "en", "uk", "kk"):
        assert "subscription_" not in t(lang, "subscription_active", expires_at="01.01.2030")
        assert "tariff_button" not in t(lang, "tariff_button", months=1, stars=50)


def test_catalogs_have_matching_keys_and_render_without_placeholders():
    languages = ("ru", "en", "uk", "kk")
    for lang in languages[1:]:
        assert set(TRANSLATIONS[lang]) == set(TRANSLATIONS["ru"]), lang

    values = {
        "name": "💎 pro",
        "code": "pro",
        "devices": 3,
        "days": 30,
        "months": 1,
        "stars": 100,
        "monthly": 100,
        "rubles": 499,
        "expires_at": "01.01.2030",
        "savings_suffix": "",
        "status": "active",
        "tariff": "pro",
        "ticket_info": "#123",
        "category": "other",
        "type": "standard",
        "theme": "style 1",
        "protocol": "happ",
        "remaining": 2,
        "username": "user",
        "auth_hash": "hash",
        "link": "https://example.com",
        "count": 1,
        "upload": "0 B",
        "download": "0 B",
        "label": "pro",
        "servers": 1,
        "model": "phone",
        "os": "Android",
        "client": "Happ",
        "last_seen": "today",
        "fingerprint": "device",
        "gb": 100,
        "until": "2026-01-01",
        "keys": "key",
        "bar": "####",
        "used": "1",
        "quota": "100",
        "days": 30,
        "server": "de",            "conns": 1,
            "proxy_line": "",
            "proxy_gb": 0,
        "extra_devices": 2,
        "target_devices": 5,
        "months_label": "+12 мес.",
        "price": "499 ₽",
        "percent": 10,
        "rubles_line": "450 ₽",
        "stars_line": "90 ⭐",
        }
    for lang in languages:
        for key, value in TRANSLATIONS[lang].items():
            fields = {field for _, field, _, _ in Formatter().parse(value) if field}
            assert fields <= values.keys(), (lang, key, fields - values.keys())
            rendered = t(lang, key, **values)
            assert "{" not in rendered and "}" not in rendered, (lang, key, rendered)


def test_device_flow_does_not_fall_back_to_russian():
    keys = (
        "custom_confirm", "open_payment", "payment_link_created", "payment_expired",
        "payment_support_text",        "custom_subscription_text", "custom_change_plan",
        "custom_upgrade_text", "custom_upgrade_selected",
        "custom_upgrade_months_value", "custom_upgrade_no_change",
        "invoice_title",
    )
    for lang in ("en", "uk", "kk"):
        for key in keys:
            assert TRANSLATIONS[lang][key] != TRANSLATIONS["ru"][key], (lang, key)


def test_upgrade_commerce_keys_exist_in_every_language():
    keys = (
        "custom_upgrade_text", "custom_upgrade_selected",
        "custom_upgrade_months_value", "custom_upgrade_no_change",
    )
    for lang in ("ru", "en", "uk", "kk"):
        for key in keys:
            assert TRANSLATIONS[lang][key].strip(), (lang, key)


def test_trial_discount_copy_does_not_name_a_device_tier():
    for lang in ("ru", "en", "uk", "kk"):
        assert "ultra" not in t(lang, "promo_applied_trial_discount").lower(), lang


def test_removed_addon_commerce_keys_are_gone_everywhere():
    # Эти ключи удалены из каталогов: экран подписки предлагает один путь
    # апгрейда вместо отдельных докупок. Исключения — трёхключевой
    # special-case плейсхолдеров и проверка их отсутствия в catalog symmetry.
    removed = (
        "custom_add_devices_text", "custom_add_devices_confirm",
        "custom_add_devices_selected", "custom_add_time_text",
        "custom_add_time_confirm", "custom_add_time_selected",
        "custom_change_plan_text",
    )
    for lang in ("ru", "en", "uk", "kk"):
        for key in removed:
            assert key not in TRANSLATIONS[lang], (lang, key)


def test_custom_subscription_details_are_rendered_as_a_quote():
    text = t("ru", "custom_subscription_text", name="deytt./custom", devices=3, expires_at="09.11.2026")

    assert text.startswith("<blockquote>")
    assert "активна до: 09.11.2026" in text
    assert text.endswith("</blockquote>")


def test_main_menu_subscription_status_is_rendered_as_a_quote():
    text = t("ru", "subscription_active", tariff="deytt./custom", expires_at="09.11.2026")

    assert text == "<blockquote>ваша подписка: deytt./custom\nактивна до: 09.11.2026</blockquote>"


def test_custom_tariff_labels_keep_ascii_command_spelling():
    for lang in ("ru", "en", "uk", "kk"):
        rendered = t(
            lang, "custom_selector_text", name="deytt./start",
            devices=1, months=1, proxy_gb=0, rubles=499,
        )
        assert "deytt./start" in rendered
        assert "deytt.⁄start" not in rendered
