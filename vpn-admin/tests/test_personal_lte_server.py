import importlib.util
from pathlib import Path

import pytest


MODULE = Path(__file__).resolve().parents[2] / "server-configs" / "xray" / "personal_lte.py"
spec = importlib.util.spec_from_file_location("personal_lte_server", MODULE)
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


def test_server_keeps_only_active_owner_and_bounded_settings():
    source = {"inbounds": [{"port": 20443, "protocol": "vless", "settings": {"clients": [
        {"id": "example", "email": "tg-123@deytt.invalid", "level": 0},
        {"id": "other", "email": "tg-456@deytt.invalid", "level": 0},
    ]}}]}
    clients = server.active_client(source, "123")
    assert len(clients) == 1 and clients[0]["email"] == "tg-123@deytt.invalid"
    config = server.build_config(clients)
    inbound = config["inbounds"][0]
    assert inbound["listen"] == "127.0.0.1"
    assert inbound["streamSettings"]["xhttpSettings"]["scMaxEachPostBytes"] == 4096
    assert config["api"]["listen"] == "/run/deytt-personal-lte/handler.sock"
    assert config["api"]["services"] == ["StatsService", "HandlerService"]
    assert config["policy"]["levels"]["0"]["connIdle"] == 1800
    assert server.active_client(source, "789") == []
    with pytest.raises(ValueError):
        server.active_client(source, "not-an-id")


def test_client_revocation_removes_the_owner():
    source = {"inbounds": [{"port": 20443, "protocol": "vless", "settings": {"clients": []}}]}
    assert server.build_config(server.active_client(source, "123"))["inbounds"][0]["settings"]["clients"] == []


@pytest.mark.parametrize("fail", [False, True])
def test_installer_restores_existing_nginx(tmp_path, monkeypatch, fail):
    installer_path = MODULE.with_name("install_personal_lte.py")
    installer_spec = importlib.util.spec_from_file_location("personal_lte_install", installer_path)
    installer = importlib.util.module_from_spec(installer_spec)
    installer_spec.loader.exec_module(installer)
    repo = tmp_path / "repo"
    (repo / "server-configs/xray").mkdir(parents=True)
    (repo / "server-configs/nginx").mkdir(parents=True)
    (repo / "server-configs/systemd").mkdir(parents=True)
    main_config = tmp_path / "main.json"
    main_config.write_text('{"inbounds": []}')
    (repo / "server-configs/xray/personal_lte.py").write_text(
        f'from pathlib import Path\nSOURCE = Path({str(main_config)!r})\n'
        'def active_client(config, owner): return [{"id": "test"}]\n', encoding="utf-8"
    )
    (repo / "server-configs/nginx/de-personal-lte.conf").write_text("test snippet")
    for unit in installer.UNITS:
        (repo / "server-configs/systemd" / unit).write_text("test unit")
    nginx = tmp_path / "de.conf"
    original = (installer.MARKER + "\n") * 3
    nginx.write_text(original)
    unit_dir = tmp_path / "units"
    unit_dir.mkdir()
    monkeypatch.setattr(installer, "REPO", repo)
    monkeypatch.setattr(installer, "NGINX", nginx)
    monkeypatch.setattr(installer, "STATE", tmp_path / "state")
    monkeypatch.setattr(installer, "ENV", tmp_path / "etc/personal-lte.env")
    monkeypatch.setattr(installer, "SNIPPET", tmp_path / "snippets/lte.conf")
    monkeypatch.setattr(installer, "SCRIPT", tmp_path / "lib/personal_lte.py")
    monkeypatch.setattr(installer, "UNIT_DIR", unit_dir)
    calls = []

    def fake_run(*args):
        calls.append(args)
        if fail and args == ("nginx", "-t") and calls.count(args) == 1:
            raise RuntimeError("synthetic validation failure")

    monkeypatch.setattr(installer, "run", fake_run)
    monkeypatch.setattr(installer.subprocess, "run", lambda *args, **kwargs: None)
    if fail:
        with pytest.raises(RuntimeError, match="synthetic"):
            installer.install("123")
    else:
        installer.install("123")
        assert nginx.read_text().count(installer.INCLUDE) == 3
        assert installer.ENV.read_text() == "DEYTT_LTE_OWNER_TG_ID=123\n"
        installer.rollback()
    assert nginx.read_text() == original
    assert not installer.ENV.exists() and not installer.SNIPPET.exists()
    assert not installer.STATE.exists()
