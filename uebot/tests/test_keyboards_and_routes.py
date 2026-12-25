"""Structural audit: every rendered button is valid and has a reachable handler."""

import ast
import inspect
import struct
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from aiogram.types import InlineKeyboardMarkup

import config
import keyboards

ROOT = Path(__file__).parents[1]


def all_keyboard_variants():
    yield keyboards.main_menu_kb()
    yield keyboards.main_menu_kb(has_subscription=True)
    yield keyboards.main_menu_kb(has_subscription=True, has_custom_subscription=True)
    yield keyboards.onboarding_kb("https://t.me/example")
    yield keyboards.onboarding_kb("")
    yield keyboards.required_channel_kb("https://t.me/example")
    yield keyboards.tariff_kb(config.TARIFFS)
    yield keyboards.payment_method_kb(code="pro")
    yield keyboards.platega_payment_kb("https://pay.example/tx", code="pro")
    yield keyboards.payment_success_kb()
    yield keyboards.payment_support_kb()
    yield keyboards.custom_subscription_kb()
    yield keyboards.custom_subscription_kb(can_change_plan=False)
    yield keyboards.custom_plan_kb(4, 12)
    yield keyboards.custom_upgrade_kb(2, 5, 12)
    yield keyboards.back_kb()
    yield keyboards.keys_empty_kb()
    yield keyboards.keys_created_kb("https://example.com/sub")
    yield keyboards.keys_manage_hysteria_kb("https://example.com/sub")
    yield keyboards.keys_manage_awg_kb("https://example.com/open")
    yield keyboards.retry_or_back_kb()
    yield keyboards.help_kb()
    yield keyboards.language_kb()
    yield keyboards.settings_kb()
    yield keyboards.theme_kb(current_theme="theme2")
    yield keyboards.ticket_category_kb()
    yield keyboards.ticket_protocol_kb()
    yield keyboards.ticket_preview_kb(has_details=False)
    yield keyboards.ticket_preview_kb(has_details=True)
    yield keyboards.ticket_sent_kb()
    yield keyboards.support_confirm_kb()
    yield keyboards.survey_protocol_choice_kb()
    yield keyboards.survey_yes_no_kb("works")
    yield keyboards.survey_obfs_type_kb("obfs")
    yield keyboards.survey_server_choice_kb("server")
    yield keyboards.survey_confirm_kb()
    yield keyboards.support_waiting_kb()
    yield keyboards.close_ticket_kb()
    yield keyboards.new_ticket_after_close_kb()
    yield keyboards.error_with_connection_kb()
    yield keyboards.reset_keys_confirm_kb()


def test_every_keyboard_function_builds_valid_telegram_buttons():
    rendered = list(all_keyboard_variants())
    assert len(rendered) >= len([
        obj for _, obj in inspect.getmembers(keyboards, inspect.isfunction)
        if obj.__module__ == keyboards.__name__
    ])
    for markup in rendered:
        assert isinstance(markup, InlineKeyboardMarkup)
        assert markup.inline_keyboard
        for row in markup.inline_keyboard:
            assert row
            for button in row:
                assert button.text.strip()
                destinations = [button.callback_data, button.url]
                assert sum(value is not None for value in destinations) == 1
                if button.callback_data:
                    assert len(button.callback_data.encode()) <= 64
                if button.url:
                    assert button.url.startswith(("https://", "http://"))


def test_connect_management_exposes_download_url():
    markup = keyboards.keys_manage_connect_kb("ru")
    handoff_links = [
        button.url
        for row in markup.inline_keyboard
        for button in row
        if button.url
    ]

    assert handoff_links == ["https://deytt.space/connect"]



def test_settings_theme_controls_have_consistent_emoji_labels():
    settings = keyboards.settings_kb("ru").inline_keyboard
    theme = keyboards.theme_kb("ru", current_theme="theme2").inline_keyboard

    assert settings[0][0].callback_data == "settings_gmail"
    assert settings[1][0].text == "🎨 выбрать тему"
    assert settings[2][0].text == "🌍 язык/language"
    assert settings[3][0].text == "← назад"
    assert theme[0][0].text.startswith("🖊️ ")
    assert theme[1][0].text.startswith("✓ 🖼️ ")
    assert theme[2][0].text.startswith("🧪 ")


def test_information_document_screen_has_only_back_to_documents():
    document = keyboards.info_document_kb("ru").inline_keyboard

    assert len(document) == 1
    assert document[0][0].callback_data == "menu_info"
    assert document[0][0].text == "← к документам"


def test_custom_command_keyboard_uses_close_action():
    markup = keyboards.custom_plan_kb(1, 1, "ru", close=True)
    close_button = markup.inline_keyboard[-1][0]

    assert close_button.text == "✖️ закрыть"
    assert close_button.callback_data == "custom_close"


def test_amnezia_management_has_one_external_import_action():
    import_url = (
        "https://example.com/amnezia/token/token/open"
        "?name=deytt.%2Fcustom"
    )

    markup = keyboards.keys_manage_awg_kb(import_url, "ru")
    external_buttons = [
        button
        for row in markup.inline_keyboard
        for button in row
        if button.url
    ]

    assert len(external_buttons) == 1
    assert external_buttons[0].text == "➕ добавить конфигурацию"
    assert external_buttons[0].url == import_url


def test_amnezia_management_can_import_all_or_one_server():
    markup = keyboards.keys_manage_awg_kb(
        lang="ru",
        all_url="https://example.com/amnezia/token/token/open",
        server_links=[
            {"label": "Нидерланды", "url": "https://example.com/open?server=0"},
            {"label": "Германия", "url": "https://example.com/open?server=1"},
        ],
    )
    external_buttons = [
        button for row in markup.inline_keyboard for button in row if button.url
    ]

    assert external_buttons[0].text == "➕ добавить конфигурацию"
    assert external_buttons[0].url.endswith("/open")
    assert len(external_buttons) == 1

    single_markup = keyboards.keys_manage_awg_kb(
        lang="ru",
        all_url="https://example.com/amnezia/token/token",
        server_links=[
            {"label": "Нидерланды", "url": "https://example.com/open?server_id=nl"}
        ],
    )
    single_external = [
        button for row in single_markup.inline_keyboard for button in row if button.url
    ]
    assert single_external[0].text == "➕ добавить конфигурацию"

    awg31_markup = keyboards.keys_manage_awg31_kb(
        lang="ru",
        all_url="https://example.com/amnezia/token/token?version=31",
        server_links=[
            {"label": "Нидерланды", "url": "https://example.com/open?server_id=nl"},
            {"label": "Германия", "url": "https://example.com/open?server_id=de"},
        ],
    )
    awg31_external = [
        button for row in awg31_markup.inline_keyboard for button in row if button.url
    ]
    assert len(awg31_external) == 1
    assert awg31_external[0].text == "➕ добавить конфигурацию"


def _button_callback_patterns():
    patterns = set()
    for path in ROOT.rglob("*.py"):
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.keyword) or node.arg != "callback_data":
                continue
            value = node.value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                patterns.add((value.value, False))
            elif isinstance(value, ast.JoinedStr) and value.values:
                first = value.values[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    patterns.add((first.value, True))
    return patterns


def _registered_callback_patterns():
    exact, prefixes = {"required_channel_check"}, set()
    for path in (ROOT / "handlers").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare) and any(isinstance(op, ast.Eq) for op in node.ops):
                for candidate in node.comparators:
                    if isinstance(candidate, ast.Constant) and isinstance(candidate.value, str):
                        exact.add(candidate.value)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "startswith" and node.args and isinstance(node.args[0], ast.Constant):
                    prefixes.add(node.args[0].value)
                elif node.func.attr == "in_" and node.args and isinstance(node.args[0], (ast.List, ast.Tuple)):
                    exact.update(
                        item.value for item in node.args[0].elts
                        if isinstance(item, ast.Constant) and isinstance(item.value, str)
                    )
    return exact, prefixes


def test_every_callback_button_has_a_registered_handler():
    exact, prefixes = _registered_callback_patterns()
    missing = []
    for value, dynamic in _button_callback_patterns():
        matches = value in exact or any(
            value.startswith(prefix) or (dynamic and prefix.startswith(value))
            for prefix in prefixes
        )
        if not matches:
            missing.append(value)
    assert missing == []


def test_all_configured_banners_exist_as_1280_by_720_pngs():
    assert "payment_created" in config.BANNER_PATHS
    for name, raw_path in config.BANNER_PATHS.items():
        path = Path(raw_path)
        assert path.is_file(), name
        data = path.read_bytes()
        assert data.startswith(b"\x89PNG\r\n\x1a\n"), name
        width, height = struct.unpack(">II", data[16:24])
        assert (width, height) == (1280, 720), name
        assert path.stat().st_size < 10 * 1024 * 1024, name


def test_all_theme_banner_variants_exist_as_1280_by_720_pngs():
    assert config.BANNER_THEME_PATHS["theme2"]["theme"] != config.BANNER_PATHS["theme"]
    for name in config.BANNER_PATHS:
        if name != "theme":
            assert config.BANNER_THEME_PATHS["theme2"][name] == config.BANNER_PATHS[name]
    assert config.BANNER_THEME_PATHS["theme3"] != config.BANNER_PATHS
    for theme, paths in config.BANNER_THEME_PATHS.items():
        for name, raw_path in paths.items():
            path = Path(raw_path)
            assert path.is_file(), f"{theme}/{name}"
            data = path.read_bytes()
            assert data.startswith(b"\x89PNG\r\n\x1a\n"), f"{theme}/{name}"
            width, height = struct.unpack(">II", data[16:24])
            assert (width, height) == (1280, 720), f"{theme}/{name}"
