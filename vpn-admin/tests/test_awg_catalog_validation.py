"""Import validation must inspect the endpoint's server, not local awg0."""
import json
from unittest.mock import AsyncMock

import pytest

from app.config import settings
from app.awg_config import STANDARD_AWG_PARAMS_TEXT
from app.protocols import ProtocolManager


@pytest.fixture
def regional(monkeypatch):
    server = {
        'id': 'fi', 'host': 'fi.example.test', 'port': 51824,
        'interface': 'awg4', 'ssh_host': 'edge.example.test', 'ssh_port': 2200,
        'ssh_user': 'root', 'ssh_key': '/run/test-key', 'known_hosts': '/run/test-hosts',
    }
    monkeypatch.setattr(settings, 'awg15_servers_json', json.dumps([server]))
    config = (
        '[Interface]\nPrivateKey = test-client-private\nAddress = 10.90.0.2/32\n'
        + STANDARD_AWG_PARAMS_TEXT
        + '\n[Peer]\nPublicKey = test-server-public\nEndpoint = fi.example.test:51824\n'
    )
    manager = ProtocolManager()
    manager._run_cmd = AsyncMock(side_effect=[
        'test-server-public',
        'jc: 4\njmin: 40\njmax: 70\ns1: 17\ns2: 11\ni1: 3',
        'test-client-public\t10.90.0.2/32',
    ])
    return manager, config


@pytest.mark.asyncio
async def test_remote_catalog_profile_uses_its_own_runtime(regional):
    manager, config = regional
    await manager.validate_standard_awg_for_issue(config, 'test-client-public')
    for call in manager._run_cmd.call_args_list:
        args = call.args
        assert args[0] == 'ssh'
        assert 'StrictHostKeyChecking=yes' in args
        assert 'UserKnownHostsFile=/run/test-hosts' in args
        assert 'HostKeyAlias=edge.example.test' in args
        assert 'root@edge.example.test' in args
        assert 'awg4' in args[-1]


def test_remote_awg_mutations_pin_the_catalog_host_key_alias(regional):
    manager, _ = regional
    args = manager._remote_awg_ssh_args(
        json.loads(settings.awg15_servers_json)[0], 'awg set awg4 peers'
    )

    assert 'HostKeyAlias=edge.example.test' in args


@pytest.mark.asyncio
@pytest.mark.parametrize('replacement', ['wrong-server-public', 'test-server-public'])
async def test_remote_catalog_rejects_wrong_key_or_missing_peer(regional, replacement):
    manager, config = regional
    manager._run_cmd.side_effect = [replacement, 'jc: 4\njmin: 40\njmax: 70\ns1: 17\ns2: 11\ni1: 3', '']
    with pytest.raises(RuntimeError, match='server peer'):
        await manager.validate_standard_awg_for_issue(config, 'test-client-public')


@pytest.mark.asyncio
async def test_unknown_endpoint_is_not_used_as_an_ssh_destination(regional):
    manager, config = regional
    with pytest.raises(RuntimeError, match='catalog'):
        await manager.validate_standard_awg_for_issue(config.replace('fi.example.test', 'other.example.test'), 'test-client-public')
    manager._run_cmd.assert_not_called()


@pytest.mark.asyncio
async def test_incomplete_remote_catalog_fails_before_local_fallback(regional, monkeypatch):
    manager, config = regional
    catalog = json.loads(settings.awg15_servers_json)
    del catalog[0]['ssh_key']
    monkeypatch.setattr(settings, 'awg15_servers_json', json.dumps(catalog))
    with pytest.raises(RuntimeError, match='SSH settings'):
        await manager.validate_standard_awg_for_issue(config, 'test-client-public')
    manager._run_cmd.assert_not_called()


@pytest.mark.asyncio
async def test_standard_local_profile_still_uses_local_runtime(regional, monkeypatch):
    manager, config = regional
    monkeypatch.setattr(settings, 'awg15_servers_json', '[]')
    await manager.validate_standard_awg_for_issue(
        config.replace('fi.example.test:51824', 'awg.deytt.space:51820'), 'test-client-public'
    )
    assert all(call.args[0] == 'sudo' for call in manager._run_cmd.call_args_list)


def test_italy_awg_meta_and_manifest_resolution(monkeypatch):
    from app.routers.subscriptions import (
        _amnezia_server_meta,
        _amnezia_server_label,
        _amnezia_server_manifest,
    )
    italy_catalog_item = {
        'id': 'it', 'short_label': 'IT', 'label': 'Италия',
        'host': 'tr-it.deytt.space', 'port': 51829,
    }
    monkeypatch.setattr(settings, 'awg31_servers_json', json.dumps([italy_catalog_item]))

    # Direct match with cascade host/port
    meta_cascade = _amnezia_server_meta({'host': 'tr-it.deytt.space', 'port': 51829}, 0, version='31')
    assert meta_cascade['id'] == 'it'
    assert meta_cascade['short_label'] == 'IT'
    assert meta_cascade['label'] == 'Италия'

    # Legacy direct endpoint match
    meta_legacy = _amnezia_server_meta({'host': 'it.deytt.space', 'port': 51825}, 0, version='31')
    assert meta_legacy['id'] == 'it'
    assert meta_legacy['short_label'] == 'IT'
    assert meta_legacy['label'] == 'Италия'

    # Manifest check
    manifest = _amnezia_server_manifest([{'host': 'it.deytt.space', 'port': 51825}], version='31')
    assert manifest == [{'id': 'it', 'label': 'Италия', 'short_label': 'IT'}]

    # US fallback label check outside catalog
    monkeypatch.setattr(settings, 'awg_server_labels_json', json.dumps({'us.deytt.space:51824': 'США'}))
    meta_us = _amnezia_server_meta({'host': 'us.deytt.space', 'port': 51824}, 0, version='31')
    assert meta_us['short_label'] == 'US'


