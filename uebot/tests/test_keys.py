"""Регрессионные тесты генерации VPN-ключей."""

import base64
import json
from types import SimpleNamespace
import zlib
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest

from handlers import keys
from handlers._keys import awg, reset as key_reset


def decode_vpn_key(value):
    payload = value.removeprefix("vpn://")
    payload += "=" * (-len(payload) % 4)
    encoded = base64.urlsafe_b64decode(payload)
    decoded = zlib.decompress(encoded[4:])
    assert int.from_bytes(encoded[:4], byteorder="big") == len(decoded)
    return json.loads(decoded)


def test_vpn_key_uses_qt_compression_and_amnezia_field_names():
    config = """[Interface]
PrivateKey = private
Address = 10.8.0.2/32
Jc = 4
Jmin = 40
Jmax = 70

[Peer]
PublicKey = public
Endpoint = vpn.example.com:51820
AllowedIPs = 0.0.0.0/0
"""

    decoded = decode_vpn_key(
        keys._awg_config_to_vpn_key(config, "vpn.example.com", 51820)
    )
    awg = decoded["containers"][0]["awg"]
    assert "last_config" in awg
    assert "lastConfig" not in awg


def test_remote_awg_command_pins_host_key_and_identity_file():
    server = {
        "ssh_host": "de.example",
        "ssh_port": 2200,
        "ssh_user": "root",
        "ssh_key": "/home/deploy/.ssh/de-awg",
        "known_hosts": "/home/deploy/.ssh/known_hosts",
    }

    command = awg.remote_awg_command(server, "/usr/bin/awg", "show", "awg0")

    assert "StrictHostKeyChecking=yes" in command
    assert "UserKnownHostsFile=/home/deploy/.ssh/known_hosts" in command
    assert "HostKeyAlias=de.example" in command
    assert "-i" in command
    assert "/home/deploy/.ssh/de-awg" in command
    assert command[-1] == "/usr/bin/awg show awg0"


@pytest.mark.asyncio
async def test_remote_awg_peer_uses_pinned_ssh_and_rolls_config_append():
    server = {
        "interface": "awg0",
        "conf": "/etc/amnezia/amneziawg/awg0.conf",
        "ssh_host": "de.example",
        "ssh_port": 2200,
        "ssh_user": "root",
        "ssh_key": "/home/deploy/.ssh/de-awg",
        "known_hosts": "/home/deploy/.ssh/known_hosts",
    }
    calls = []

    async def run_cmd(*args, **kwargs):
        calls.append((args, kwargs))
        return 0, "", ""

    deps = SimpleNamespace(AWG_PATH="/usr/bin/awg", _run_cmd=run_cmd)
    await awg.add_awg_peer(server, "A" * 43 + "=", "10.8.0.2", deps=deps)

    assert len(calls) == 2
    assert calls[0][0][-1].startswith("/usr/bin/awg set awg0 peer")
    assert "StrictHostKeyChecking=yes" in calls[0][0]
    assert calls[1][1]["input_data"] is None
    assert "printf" in calls[1][0][-1]


@pytest.mark.asyncio
async def test_remove_awg_peer_removes_runtime_and_persistent_peer(tmp_path):
    pubkey = "B" * 43 + "="
    config = tmp_path / "awg0.conf"
    config.write_text(
        "[Interface]\nAddress = 10.8.0.1/24\n\n"
        f"[Peer]\nPublicKey = {pubkey}\nAllowedIPs = 10.8.0.2/32\n",
        encoding="utf-8",
    )
    commands = []

    async def run_cmd(*args, **kwargs):
        commands.append(args)
        return 0, "", ""

    deps = SimpleNamespace(
        AWG_INTERFACES={51820: {"interface": "awg0", "conf": str(config)}},
        AWG_PATH="/usr/bin/awg",
        _run_cmd=run_cmd,
        logger=SimpleNamespace(info=lambda *args: None, warning=lambda *args: None),
    )

    assert await awg.remove_awg_peer(pubkey, deps=deps)
    assert "PublicKey = " not in config.read_text(encoding="utf-8")
    assert commands == [("sudo", "/usr/bin/awg", "set", "awg0", "peer", pubkey, "remove")]


@pytest.mark.asyncio
async def test_remove_awg_peer_keeps_config_when_runtime_remove_fails(tmp_path):
    pubkey = "C" * 43 + "="
    config = tmp_path / "awg0.conf"
    original = f"[Peer]\nPublicKey = {pubkey}\nAllowedIPs = 10.8.0.3/32\n"
    config.write_text(original, encoding="utf-8")

    async def run_cmd(*args, **kwargs):
        return 1, "", "peer not found"

    deps = SimpleNamespace(
        AWG_INTERFACES={51820: {"interface": "awg0", "conf": str(config)}},
        AWG_PATH="/usr/bin/awg",
        _run_cmd=run_cmd,
        logger=SimpleNamespace(info=lambda *args: None, warning=lambda *args: None),
    )

    assert not await awg.remove_awg_peer(pubkey, deps=deps)
    assert config.read_text(encoding="utf-8") == original


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tariff_code", "device_limit", "username", "expected"),
    [
        ("custom_3_1", 3, "@example_user", "deytt./plus @example_user"),
        ("ultra", None, "example_peer", "deytt./family @example_peer"),
        ("ultra", 30, "example_peer", "deytt./ultra @example_peer"),
        ("pro", 5, "invalid-name", "deytt./pro"),
        ("plus", 3, "", "deytt./plus"),
    ],
)
async def test_amnezia_profile_name_contains_tariff_and_username(
    monkeypatch, tariff_code, device_limit, username, expected
):
    monkeypatch.setattr(
        keys.Database,
        "get_user",
        AsyncMock(return_value={
            "subscription_tariff_code": tariff_code,
            "subscription_device_limit": device_limit,
            "username": username,
        }),
    )

    assert await keys._subscription_display_name(101) == expected


def test_amnezia_launcher_url_preserves_profile_name_with_username(monkeypatch):
    monkeypatch.setattr(keys, "SERVER_URL", "https://vpn.example.com")

    url = keys._generate_amnezia_url_for_description(
        "subscription-token", "deytt./custom @example_user"
    )
    parsed = urlsplit(url)

    assert parsed.path == "/amnezia/token/subscription-token"
    assert parse_qs(parsed.query) == {
        "version": ["15"],
        "name": ["deytt./custom @example_user"],
    }


def test_happ_subscription_links_use_the_stable_host(monkeypatch):
    monkeypatch.setattr(keys, "SERVER_URL", "https://legacy.example.com")
    monkeypatch.setattr(keys, "HAPP_SUBSCRIPTION_HOST", "auto.deytt.space")

    assert keys._generate_hysteria_url("subscription-token") == (
        "https://auto.deytt.space/sub/token/subscription-token"
    )

    old_url = "https://legacy.example.com/sub/token/subscription-token?format=hysteria"
    assert keys._normalize_hysteria_url(old_url) == (
        "https://auto.deytt.space/sub/token/subscription-token"
    )


def test_awg31_import_url_opens_server_picker(monkeypatch):
    monkeypatch.setattr(keys, "SERVER_URL", "https://vpn.example.com")

    url = keys._generate_amnezia_url_for_description(
        "subscription-token", "deytt./pro", version="31"
    )
    parsed = urlsplit(url)

    assert parsed.path == "/amnezia/token/subscription-token"
    assert parse_qs(parsed.query) == {"version": ["31"], "name": ["deytt./pro"]}


@pytest.mark.asyncio
async def test_awg_generation_rolls_back_database_when_peer_add_fails(
    monkeypatch, tmp_path
):
    conf_path = tmp_path / "awg0.conf"
    conf_path.write_text("", encoding="utf-8")
    monkeypatch.setitem(
        keys.AWG_INTERFACES,
        51820,
        {
            "interface": "awg0",
            "conf": str(conf_path),
            "subnet_base": "10.8.0.",
        },
    )

    async def fake_run_cmd(*args, **kwargs):
        if "genkey" in args:
            return 0, "private-key", ""
        if "pubkey" in args:
            return 0, "A" * 43 + "=", ""
        if "remove" in args:
            return 0, "", ""
        return 1, "", "permission denied"

    async def fake_fetch(*args, **kwargs):
        return []

    async def fake_create_client(*args, **kwargs):
        return 42

    async def fake_get_user(*args, **kwargs):
        return {"access_type": "premium", "subscription_device_limit": 1}

    async def fake_fetchrow(*args, **kwargs):
        return None

    deactivated = []

    async def fake_deactivate(*args):
        deactivated.append(args[-1])
        return True

    async def fake_pubkey(interface):
        return "B" * 43 + "="

    async def fake_endpoint(port):
        return f"vpn.example.com:{port}"

    monkeypatch.setattr(keys, "_run_cmd", fake_run_cmd)
    monkeypatch.setattr(keys, "_get_server_pubkey", fake_pubkey)
    monkeypatch.setattr(keys, "_get_server_endpoint", fake_endpoint)
    monkeypatch.setattr(keys.Database, "fetch", fake_fetch)
    monkeypatch.setattr(keys.Database, "get_user", fake_get_user)
    monkeypatch.setattr(keys.Database, "fetchrow", fake_fetchrow)
    monkeypatch.setattr(keys.Database, "create_client", fake_create_client)
    monkeypatch.setattr(keys.Database, "deactivate_client", fake_deactivate)

    with pytest.raises(RuntimeError, match="awg set peer failed"):
        await keys._generate_awg_config(1, 51820, max_retries=1)

    assert deactivated == [42]
    assert conf_path.read_text(encoding="utf-8") == ""


@pytest.mark.asyncio
async def test_awg31_generation_uses_server_profile_and_separate_client_type(tmp_path):
    header_key = base64.b64encode(b"H" * 32).decode()
    conf_path = tmp_path / "awg3.conf"
    conf_path.write_text(
        "[Interface]\n"
        "Address = 10.8.3.1/24\n"
        "ListenPort = 51823\n"
        "PrivateKey = server-private\n"
        "Jc = 8\nJmin = 50\nJmax = 100\n"
        "S1 = 25\nS2 = 15\nS3 = 17\nS4 = 21\n"
        "H1 = 5\nH2 = 10\nH3 = 15\nH4 = 20\nI1 = 7\n"
        f"HeaderProtectionKey = {header_key}\n"
        "RandomTrailers = true\nDisableCookies = true\n",
        encoding="utf-8",
    )
    created = {}

    async def fake_run_cmd(*args, **kwargs):
        if "genkey" in args:
            return 0, "client-private", ""
        if "pubkey" in args:
            return 0, "C" * 43 + "=", ""
        return 0, "", ""

    async def fake_create_client(**kwargs):
        created.update(kwargs)
        return 17

    deps = SimpleNamespace(
        AWG31_PORT=51823,
        AWG_INTERFACES={51823: {
            "interface": "awg3",
            "conf": str(conf_path),
            "subnet_base": "10.8.3.",
        }},
        AWG_PATH="/usr/bin/awg",
        _run_cmd=fake_run_cmd,
        _get_server_pubkey=AsyncMock(return_value="S" * 43 + "="),
        _get_server_endpoint=AsyncMock(return_value="awg.deytt.space:51823"),
        _ip_alloc_lock=keys.asyncio.Lock(),
        Database=SimpleNamespace(
            fetch=AsyncMock(return_value=[]),
            create_client=fake_create_client,
        ),
        logger=SimpleNamespace(
            info=lambda *args: None,
            warning=lambda *args: None,
            error=lambda *args: None,
        ),
        asyncio=keys.asyncio,
    )

    config, _, ip = await awg.generate_awg_config(
        101,
        51823,
        username="buyer",
        max_retries=1,
        client_type="wireguard31",
        awg31=True,
        deps=deps,
    )

    assert ip == "10.8.3.2"
    assert created["client_type"] == "wireguard31"
    assert created["name"] == "buyer_awg31"
    assert f"HeaderProtectionKey = {header_key}" in config
    assert "RandomTrailers = true" in config
    assert "Endpoint = awg.deytt.space:51823" in config
    assert "[Peer]" in conf_path.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_awg15_ensure_creates_one_client_per_catalog_server(monkeypatch):
    monkeypatch.setattr(keys, "AWG15_SERVERS", [
        {"id": "nl", "short_label": "NL", "label": "Нидерланды", "port": 51820},
        {"id": "de", "short_label": "DE", "label": "Германия", "port": 51821},
    ])
    monkeypatch.setattr(keys.Database, "get_user_clients", AsyncMock(return_value=[]))
    monkeypatch.setattr(keys.Database, "get_profiles", AsyncMock(return_value=[
        {"port": 51820, "config": {"awg_params": "Jc = 4"}},
        {"port": 51821, "config": {"awg_params": "Jc = 8"}},
    ]))
    calls = []

    async def fake_generate(tg_id, port, **kwargs):
        calls.append((tg_id, port, kwargs))
        return (
            f"[Interface]\nAddress = 10.8.{port - 51820}.2/32\n"
            f"[Peer]\nEndpoint = vpn.example.com:{port}",
            f"pub-{port}",
            f"10.8.{port - 51820}.2",
        )

    monkeypatch.setattr(keys, "_generate_awg_config", fake_generate)

    generated = await keys._ensure_awg15_config(101, username="buyer")

    assert [item[1] for item in calls] == [51820, 51821]
    assert [item[2]["client_name"] for item in calls] == [
        "NL_buyer_awg15_51820_101",
        "DE_buyer_awg15_51821_101",
    ]
    assert [item["port"] for item in generated] == [51820, 51821]


@pytest.mark.asyncio
async def test_awg31_ensure_creates_one_distinct_client_per_catalog_server(monkeypatch):
    monkeypatch.setattr(keys, "AWG31_BETA_ENABLED", True)
    monkeypatch.setattr(keys, "AWG31_SERVERS", [
        {"id": "nl", "short_label": "NL", "label": "Нидерланды", "port": 51823},
        {"id": "de", "short_label": "DE", "label": "Германия", "port": 51824},
    ])
    monkeypatch.setattr(keys.Database, "get_user_clients", AsyncMock(return_value=[]))
    calls = []

    async def fake_generate(tg_id, username="user", port=None, client_name=None, **kwargs):
        calls.append((tg_id, port, client_name))
        return (
            f"[Interface]\nAddress = 10.8.3.2/32\n"
            f"[Peer]\nEndpoint = vpn.example.com:{port}",
            f"pub-{port}",
            "10.8.3.2",
        )

    monkeypatch.setattr(keys, "_generate_awg31_config", fake_generate)

    generated = await keys._ensure_awg31_configs(101, username="buyer")

    assert [(item[1], item[2]) for item in calls] == [
        (51823, "NL_buyer_awg31_51823_101"),
        (51824, "DE_buyer_awg31_51824_101"),
    ]
    assert [item["port"] for item in generated] == [51823, 51824]


@pytest.mark.asyncio
async def test_amnezia_import_links_are_stable_per_server(monkeypatch):
    monkeypatch.setattr(keys, "SERVER_URL", "https://vpn.example.com")
    monkeypatch.setattr(
        keys,
        "AWG_SERVER_LABELS_JSON",
        '{"vpn.example.com:51820":"Нидерланды","vpn.example.com:51821":"Германия"}',
    )
    monkeypatch.setattr(keys, "AWG15_SERVERS", [
        {"id": "nl", "host": "vpn.example.com", "port": 51820},
        {"id": "de", "host": "vpn.example.com", "port": 51821},
    ])
    monkeypatch.setattr(keys.Database, "get_user_clients", AsyncMock(return_value=[
        {"id": 2, "type": "wireguard", "config": "[Peer]\nEndpoint = vpn.example.com:51821"},
        {"id": 1, "type": "wireguard", "config": "[Peer]\nEndpoint = vpn.example.com:51820"},
    ]))
    monkeypatch.setattr(keys.Database, "get_profiles", AsyncMock(return_value=[]))

    all_url, links = await keys._amnezia_import_links(
        101, "token", "deytt./pro", client_type="wireguard", version="15"
    )

    assert parse_qs(urlsplit(all_url).query) == {
        "version": ["15"],
        "name": ["deytt./pro"],
    }
    assert urlsplit(all_url).path == "/amnezia/token/token"
    assert [link["label"] for link in links] == ["Нидерланды", "Германия"]
    assert [link["id"] for link in links] == ["nl", "de"]
    assert [f"server_id={link['id']}" in link["url"] for link in links] == [
        True,
        True,
    ]


@pytest.mark.asyncio
async def test_reset_all_keys_removes_all_awg_peers_and_deactivates_wireguard(monkeypatch):
    from handlers._keys import reset as key_reset

    callback = SimpleNamespace(
        data="keys_reset",
        from_user=SimpleNamespace(id=101, username="buyer"),
        message=SimpleNamespace(chat=SimpleNamespace(id=101)),
        bot=SimpleNamespace(),
        answer=AsyncMock(),
    )
    removed_calls = []

    async def fake_remove_peer(pubkey, port=51820, *, host="", server=None):
        removed_calls.append((pubkey, port, host))
        return True

    monkeypatch.setattr(keys, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(keys, "_require_main_key_subscription", AsyncMock(return_value=True))
    monkeypatch.setattr(keys.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(keys.MessageManager, "send_or_edit", AsyncMock(return_value=1))
    monkeypatch.setattr(keys, "_remove_awg_peer_from_server", fake_remove_peer)
    monkeypatch.setattr(keys.Database, "get_user_clients", AsyncMock(return_value=[
        {
            "type": "wireguard",
            "client_pubkey": "A" * 43 + "=",
            "config": "[Peer]\nEndpoint = de.example.com:51820\n",
        },
        {
            "type": "wireguard31",
            "client_pubkey": "B" * 43 + "=",
            "config": "[Peer]\nEndpoint = fi.example.com:51823\n",
        },
    ]))
    monkeypatch.setattr(keys.Database, "regenerate_sub_token", AsyncMock(return_value="fresh"))
    deactivate = AsyncMock()
    monkeypatch.setattr(keys.Database, "deactivate_user_clients", deactivate)
    monkeypatch.setattr(keys.Database, "create_client", AsyncMock())
    monkeypatch.setattr(keys.Database, "execute", AsyncMock())
    monkeypatch.setattr(keys.Database, "log_action", AsyncMock())
    monkeypatch.setattr(keys, "_ensure_awg31_configs", AsyncMock())

    await key_reset.reset_all_keys(callback, deps=keys)

    assert removed_calls == [
        ("A" * 43 + "=", 51820, "de.example.com"),
        ("B" * 43 + "=", 51823, "fi.example.com"),
    ]
    deactivated_types = [call.args[1] for call in deactivate.await_args_list]
    assert "hysteria" in deactivated_types
    assert "wireguard" in deactivated_types
    assert "wireguard31" in deactivated_types


def test_keys_created_kb_has_all_five_protocol_buttons():
    kb = keys.keys_created_kb(lang="ru")
    callbacks = [btn.callback_data for row in kb.inline_keyboard for btn in row if btn.callback_data]
    assert callbacks == [
        "keys_manage_connect",
        "keys_manage_hysteria",
        "keys_manage_awg",
        "keys_manage_awg31",
        "keys_manage_proxy",
        "keys_who_connected",
        "menu_traffic",
        "back_main",
    ]


def test_keys_manage_connect_kb_links_to_download_portal():
    kb = keys.keys_manage_connect_kb(lang="ru")
    urls = [btn.url for row in kb.inline_keyboard for btn in row if btn.url]
    assert urls == ["https://deytt.space/connect"]


@pytest.mark.asyncio
async def test_reset_all_keys_reports_error_when_deactivate_returns_false(monkeypatch):
    callback = SimpleNamespace(
        answer=AsyncMock(),
        from_user=SimpleNamespace(id=77, username="alice"),
        bot=SimpleNamespace(),
        message=SimpleNamespace(chat=SimpleNamespace(id=77)),
    )
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(keys, "AWG31_BETA_ENABLED", True)
    monkeypatch.setattr(keys, "AWG31_SERVERS", [{"port": 51823}])
    monkeypatch.setattr(keys, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(keys, "_require_main_key_subscription", AsyncMock(return_value=True))
    monkeypatch.setattr(keys.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(keys.MessageManager, "send_or_edit", send)
    monkeypatch.setattr(keys, "_remove_awg_peer_from_server", AsyncMock(return_value=True))
    monkeypatch.setattr(keys.Database, "get_user_clients", AsyncMock(return_value=[]))
    monkeypatch.setattr(keys.Database, "regenerate_sub_token", AsyncMock(return_value="fresh"))
    monkeypatch.setattr(keys.Database, "deactivate_user_clients", AsyncMock(return_value=False))
    monkeypatch.setattr(keys.Database, "create_client", AsyncMock(return_value=1))
    monkeypatch.setattr(keys.Database, "execute", AsyncMock())
    monkeypatch.setattr(keys.Database, "log_action", AsyncMock())
    monkeypatch.setattr(keys, "_ensure_awg31_configs", AsyncMock())

    await key_reset.reset_all_keys(callback, deps=keys)

    last_args = send.await_args_list[-1]
    assert keys.t("ru", "keys_reset_error") in str(last_args)
    keys.Database.log_action.assert_not_awaited()

