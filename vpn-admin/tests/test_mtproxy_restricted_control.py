import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import mtproxy
from app.config import settings
from app.mtproxy import deploy, metrics, runners


HELPER = Path(__file__).parents[2] / 'server-configs/mtproxy/deytt-mtproxy-control'


def test_helper_only_accepts_literal_mtproxy_config():
    validate = runpy.run_path(str(HELPER))['validate']
    config = mtproxy.render_node_config([], port=2053, tls_domain='front.example', metrics_port=8383)
    validate(config)
    for bad in (config + '\nimport os\n', config + '\nPORT = 99\n',
                config.replace('PORT = 2053', 'PORT = __import__("os").system("true")'),
                config.replace('127.0.0.1', '0.0.0.0')):
        with pytest.raises((ValueError, SyntaxError)):
            validate(bad)


def test_restricted_transport_uses_narrow_operations(monkeypatch):
    calls = []
    monkeypatch.setattr(settings, 'mtproxy_restricted_control', True)
    monkeypatch.setattr(deploy, 'restricted_operation', lambda server, op, content: calls.append((op, content)))
    monkeypatch.setattr(metrics, 'restricted_operation', lambda server, op: 'metrics-result')
    content = mtproxy.render_node_config([], port=2053, tls_domain='front.example', metrics_port=8383)
    assert deploy._deploy_sync({}, content, True)['changed']
    assert calls == [('apply', content)]
    assert metrics._fetch_metrics_sync({}) == 'metrics-result'
    with pytest.raises(ValueError):
        runners.restricted_operation({}, 'shell')


def test_local_operation_uses_fixed_sudo_command(monkeypatch):
    calls = []
    monkeypatch.setattr(runners.subprocess, 'run', lambda args, **kwargs: calls.append((args, kwargs)) or SimpleNamespace(returncode=0, stdout='ok'))
    assert runners.restricted_operation({'mtproxy_transport': 'local'}, 'apply', 'content') == 'ok'
    assert calls[0][0] == ['sudo', '-n', '/usr/local/sbin/deytt-mtproxy-control', 'apply']
    assert calls[0][1]['input'] == 'content'


def test_remote_operation_requires_pinned_node(monkeypatch):
    monkeypatch.setattr(settings, 'mtproxy_restricted_nodes', {})
    with pytest.raises(RuntimeError, match='fingerprint'):
        runners.restricted_operation({'id': 1}, 'metrics')


def test_helper_restores_original_config_if_reload_fails(monkeypatch, tmp_path):
    module = runpy.run_path(str(HELPER))
    apply = module['apply']
    config_path = tmp_path / 'config.py'
    config_path.write_text('old config', encoding='utf-8')
    monkeypatch.setitem(apply.__globals__, 'CONFIG', str(config_path))
    monkeypatch.setattr(apply.__globals__['os'], 'chown', lambda *args: None, raising=False)
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise RuntimeError('reload failed')

    monkeypatch.setattr(apply.__globals__['subprocess'], 'run', run)
    content = mtproxy.render_node_config([], port=2053, tls_domain='front.example', metrics_port=8383)
    with pytest.raises(RuntimeError, match='reload failed'):
        apply(content)
    assert config_path.read_text(encoding='utf-8') == 'old config'
    assert len(calls) == 2
