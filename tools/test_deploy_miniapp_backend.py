"""Synthetic deployment guards and exact rollback; no services/network calls."""

import hashlib
import os
import json
from pathlib import Path
import stat
import types

import pytest


def git_blob_id(data):
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


@pytest.fixture
def helper():
    source = Path(__file__).with_name('deploy-miniapp-backend.sh').read_text(encoding='utf-8')
    embedded = source.split("<<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
    module = types.ModuleType('deploy_backend_test')
    exec(compile(embedded, 'deploy-miniapp-backend.sh:python', 'exec'), module.__dict__)
    return module


@pytest.fixture
def deployment(tmp_path, helper, monkeypatch):
    repo, runtime, backups = (tmp_path / name for name in ('source', 'runtime', 'backups'))
    repo.mkdir()
    runtime.mkdir()
    baseline = {'uebot/bot.py': b'original = 1\n', 'vpn-admin/app/entry.py': b'original = 2\n'}
    intended = {'uebot/bot.py': b'changed = 1\n', 'vpn-admin/app/entry.py': b'changed = 2\n',
                'uebot/payments/new_bridge.py': b'new_bridge = 1\n',
                'vpn-admin/tests/test_coverage.py': b'ignored_test = 1\n'}
    for path, data in intended.items():
        destination = repo / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    for path, data in baseline.items():
        destination = runtime / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data.replace(b'\n', b'\r\n'))
    state = {'dirty': False, 'head': 'a' * 40, 'baseline': 'b' * 40, 'known_versions': {},
             'changes': [('M' if path in baseline else 'A', path) for path in intended]}
    operation = helper.Deployment(repo, runtime, backups)

    def git(*args):
        if args[0] == 'status':
            return b'?? unexpected.py\0' if state['dirty'] else b''
        if args == ('rev-parse', '--show-toplevel'):
            return str(repo).encode()
        if args == ('branch', '--show-current'):
            return b'main\n'
        if args == ('rev-parse', 'HEAD'):
            return state['head'].encode()
        if args[0] == 'rev-parse':
            return state['baseline'].encode()
        if args[0] == 'merge-base':
            return b''
        if args[0] == 'diff':
            return ''.join(f'{status}\0{path}\0' for status, path in state['changes']).encode()
        if args[0] == 'rev-list':
            path = args[-1]
            versions = state['known_versions'].get(path)
            if versions is None:
                versions = [data for data in (baseline.get(path), intended.get(path)) if data is not None]
            elif helper.FULL_ADMIN_BASELINE in args and path in baseline:
                versions = [*versions, baseline[path]]
            return ''.join(f'{git_blob_id(data)} {path}\n' for data in versions).encode()
        if args[0] == 'show':
            revision, path = args[1].split(':', 1)
            return (intended if revision == state['head'] else baseline)[path]
        raise AssertionError(f'Unexpected Git command: {args[0]}')

    monkeypatch.setattr(operation, 'git', git)
    return operation, state, baseline, intended


def portable_install_modes(entries, repo):
    # Windows chmod cannot represent POSIX group/other write bits. Keep the
    # synthetic byte/rollback checks runnable; production still verifies 0644.
    if os.name == 'nt':
        for entry in entries:
            if entry['old'] is None:
                entry['metadata']['mode'] = stat.S_IMODE((repo / entry['path']).stat().st_mode)


def test_openflux_scope_keeps_default_guard_and_limits_manifest(deployment, helper):
    operation, state, baseline, intended = deployment
    assert operation.baseline_ref == helper.BASELINE == '4780b05'
    for index, path in enumerate(sorted(helper.OPENFLUX_PATHS)):
        intended[path] = f'openflux_change_{index} = 1\n'.encode()
        destination = operation.repo / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(intended[path])
        if path != 'vpn-admin/app/openflux.py':
            baseline[path] = f'openflux_original_{index} = 1\n'.encode()
            target = operation.runtime / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(baseline[path])
        state['changes'].append(('M' if path in baseline else 'A', path))
    scoped = helper.Deployment(operation.repo, operation.runtime, operation.backups, scope='openflux')
    scoped.git = operation.git
    entries = scoped.preflight()
    assert scoped.baseline_ref == helper.OPENFLUX_BASELINE
    assert {entry['path'] for entry in entries} == helper.OPENFLUX_PATHS
    assert not scoped.backups.exists()


def test_openflux_scope_refuses_unreviewed_runtime_drift(deployment, helper):
    operation, state, baseline, intended = deployment
    path = 'vpn-admin/main.py'
    baseline[path], intended[path] = b'before = 1\n', b'after = 1\n'
    (operation.repo / path).write_bytes(intended[path])
    (operation.runtime / path).write_bytes(b'unrelated_runtime_change = 1\n')
    state['changes'].append(('M', path))
    scoped = helper.Deployment(operation.repo, operation.runtime, operation.backups, scope='openflux')
    scoped.git = operation.git
    with pytest.raises(helper.Refused, match='Runtime baseline drift'):
        scoped.preflight()
    assert not scoped.backups.exists()


def test_unknown_scope_is_refused(helper):
    with pytest.raises(helper.Refused, match='Unknown deployment scope'):
        helper.Deployment(scope='all')


def test_full_admin_scope_includes_runtime_assets_and_dependencies(deployment, helper):
    operation, state, _, intended = deployment
    additions = {
        'vpn-admin/templates/notifications.html': b'<main>notifications</main>\n',
        'vpn-admin/static/css/notifications.css': b'.notifications { display: block; }\n',
        'vpn-admin/static/js/notifications.js': b'void 0;\n',
        'vpn-admin/requirements.txt': b'fastapi\ncryptography>=42,<47\n',
        'vpn-admin/.env.example': b'EXAMPLE=value\n',
    }
    for path, data in additions.items():
        target = operation.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        intended[path] = data
        state['changes'].append(('A', path))
    scoped = helper.Deployment(operation.repo, operation.runtime, operation.backups, scope='full-admin')
    scoped.git = operation.git
    assert scoped.baseline_ref == helper.FULL_ADMIN_BASELINE

    entries = scoped.preflight()

    assert {entry['path'] for entry in entries} == {
        'uebot/bot.py', 'vpn-admin/app/entry.py', 'uebot/payments/new_bridge.py',
        'vpn-admin/templates/notifications.html', 'vpn-admin/static/css/notifications.css',
        'vpn-admin/static/js/notifications.js', 'vpn-admin/requirements.txt',
    }
    assert not operation.backups.exists()


def test_full_admin_scope_accepts_known_runtime_history_and_restores_deletions(deployment, helper):
    operation, state, baseline, _ = deployment
    history = b'historic_runtime_version = 1\n'
    (operation.runtime / 'uebot/bot.py').write_bytes(history)
    state['known_versions']['uebot/bot.py'] = [baseline['uebot/bot.py'], history]
    path = 'vpn-admin/templates/legacy.html'
    old = b'<main>legacy</main>\n'
    baseline[path] = old
    target = operation.runtime / path
    target.parent.mkdir(parents=True)
    target.write_bytes(old.replace(b'\n', b'\r\n'))
    state['changes'].append(('D', path))
    state['known_versions'][path] = [old]

    scoped = helper.Deployment(operation.repo, operation.runtime, operation.backups, scope='full-admin')
    scoped.git = operation.git
    entries = scoped.preflight()
    deletion = next(entry for entry in entries if entry['path'] == path)
    assert deletion['intended'] is None and deletion['needs_install']
    portable_install_modes(entries, operation.repo)
    scoped.make_backup()
    scoped.install()
    assert not target.exists()

    scoped.rollback()

    assert target.read_bytes() == old.replace(b'\n', b'\r\n')
    for name, data in baseline.items():
        if name == 'uebot/bot.py':
            expected = history
        else:
            expected = data.replace(b'\n', b'\r\n')
        assert (operation.runtime / name).read_bytes() == expected


def test_full_admin_scope_rejects_unknown_runtime_drift(deployment, helper):
    operation, state, baseline, intended = deployment
    path = 'uebot/bot.py'
    drift = b'local production change = 1\n'
    (operation.runtime / path).write_bytes(drift)
    state['known_versions'][path] = [baseline[path], intended[path]]
    scoped = helper.Deployment(operation.repo, operation.runtime, operation.backups, scope='full-admin')
    scoped.git = operation.git

    with pytest.raises(helper.Refused, match='Runtime baseline drift'):
        scoped.preflight()
    assert not operation.backups.exists()


def test_exact_reviewed_production_hash_is_the_only_extra_runtime_baseline(deployment, helper, monkeypatch):
    operation, _, _, _ = deployment
    path = 'vpn-admin/app/openflux.py'
    data = b'production-only-but-reviewed = True\n'
    operation.known_blobs[path] = set()
    operation.known_blobs['vpn-admin/app/other.py'] = set()
    monkeypatch.setitem(helper.APPROVED_RUNTIME_BASELINES, path, frozenset({helper.sha(data)}))

    assert operation.known_runtime_version(path, data)
    assert not operation.known_runtime_version(path, data + b'changed\n')
    assert not operation.known_runtime_version('vpn-admin/app/other.py', data)


def test_full_admin_scope_accepts_exact_release_baseline_blob(deployment, helper):
    operation, state, baseline, _ = deployment
    path = 'vpn-admin/app/entry.py'
    state['known_versions'][path] = []
    scoped = helper.Deployment(operation.repo, operation.runtime, operation.backups, scope='full-admin')
    scoped.git = operation.git
    scoped.commit = state['head']

    assert scoped.known_runtime_version(path, baseline[path])


@pytest.mark.parametrize(('version', 'expected'), [
    ('41.0.7', False), ('42.0.0', True), ('46.0.3', True), ('47.0.0', False), ('invalid', False),
])
def test_cryptography_release_range(helper, version, expected):
    assert helper.cryptography_supported(version) is expected


def test_http_client_dependencies_are_pinned_in_production_requirements():
    requirements = (Path(__file__).resolve().parents[1] / 'vpn-admin' / 'requirements.txt').read_text().splitlines()
    assert 'httpcore==1.0.9' in requirements
    assert 'httpx==0.28.1' in requirements


def test_full_dependency_upgrade_is_user_scoped_and_recorded(deployment, helper, monkeypatch, tmp_path):
    operation, _, _, _ = deployment
    operation.scope = 'full-admin'
    operation.baseline = 'b' * 40
    operation.commit = 'a' * 40
    operation.backup = tmp_path / 'backup'
    operation.backup.mkdir()
    states = iter([
        {'cryptography': ('41.0.7', False), 'httpcore': (None, False), 'httpx': (None, False)},
        {'cryptography': ('46.0.7', True), 'httpcore': ('1.0.9', True), 'httpx': ('0.28.1', True)},
    ])
    calls = []
    monkeypatch.setattr(operation, 'service_user', lambda: 'nl')
    monkeypatch.setattr(operation, 'dependency_status', lambda: next(states), raising=False)
    monkeypatch.setattr(helper, 'run', lambda args, timeout=30: calls.append(args) or b'')

    operation.install_dependencies()

    assert operation.dependency_overlay_installed
    assert '--user' in calls[0] and '--break-system-packages' in calls[0]
    assert all(spec in calls[0] for spec in ('cryptography>=42,<47', 'httpcore==1.0.9', 'httpx==0.28.1'))
    assert set(operation.dependency_overlay_packages) == {'cryptography', 'httpcore', 'httpx'}
    assert operation.previous_dependency_versions == {
        'cryptography': '41.0.7', 'httpcore': None, 'httpx': None,
    }
    manifest = json.loads((operation.backup / 'manifest.json').read_text())
    assert manifest['dependency_overlay_installed'] is True
    assert set(manifest['dependency_overlay_packages']) == {'cryptography', 'httpcore', 'httpx'}
    assert manifest['previous_dependency_versions']['cryptography'] == '41.0.7'


def test_full_dependency_upgrade_refuses_to_replace_existing_user_package(deployment, helper, monkeypatch):
    operation, _, _, _ = deployment
    operation.scope = 'full-admin'
    calls = []
    monkeypatch.setattr(operation, 'dependency_status', lambda: {
        'cryptography': ('41.0.7', True), 'httpcore': (None, False), 'httpx': ('0.27.2', True),
    }, raising=False)
    monkeypatch.setattr(helper, 'run', lambda args, timeout=30: calls.append(args) or b'')

    with pytest.raises(helper.Refused, match='user-site'):
        operation.install_dependencies()
    assert calls == []


def test_partial_dependency_install_rolls_back_only_new_user_site_packages(
    deployment, helper, monkeypatch, tmp_path,
):
    operation, _, _, _ = deployment
    operation.scope = 'full-admin'
    operation.baseline = 'b' * 40
    operation.commit = 'a' * 40
    operation.backup = tmp_path / 'backup'
    operation.backup.mkdir()
    statuses = iter([
        {'cryptography': ('41.0.7', False), 'httpcore': (None, False), 'httpx': (None, False)},
        {'cryptography': ('41.0.7', False), 'httpcore': (None, False), 'httpx': ('0.28.1', True)},
        {'cryptography': ('41.0.7', False), 'httpcore': (None, False), 'httpx': (None, False)},
    ])
    calls = []

    def run(args, timeout=30):
        calls.append(args)
        if 'install' in args:
            raise helper.Refused('runuser failed, exit=1')
        return b''

    monkeypatch.setattr(operation, 'service_user', lambda: 'nl')
    monkeypatch.setattr(operation, 'dependency_status', lambda: next(statuses), raising=False)
    monkeypatch.setattr(helper, 'run', run)

    with pytest.raises(helper.Refused, match='Release dependency installation failed'):
        operation.install_dependencies()
    assert operation.dependency_overlay_packages == ['httpx']
    operation.rollback()

    assert calls[-1][-1:] == ['httpx']
    assert '--break-system-packages' in calls[-1]
    assert operation.dependency_overlay_packages == []
    assert not operation.dependency_overlay_installed


def test_rollback_refuses_unknown_dependency_overlay_state(deployment, helper, monkeypatch):
    operation, _, _, _ = deployment
    operation.dependency_overlay_status_unknown = True
    calls = []
    monkeypatch.setattr(helper, 'run', lambda args, timeout=30: calls.append(args) or b'')

    with pytest.raises(helper.Refused, match='runtime dependency overlay status'):
        operation.rollback()

    assert calls == []


def test_full_release_mfa_check_uses_systemd_environment_without_exposing_key(deployment, helper, monkeypatch, tmp_path):
    operation, _, _, _ = deployment
    operation.service_user = lambda: 'nl'
    key = 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA='
    env_file = tmp_path / 'backend.env'
    env_file.write_text('ADMIN_MFA_ENCRYPTION_KEY=' + key + '\n')
    monkeypatch.setattr(helper, 'SERVICE_ENV_FILE', env_file, raising=False)
    seen = {}

    def validate(args, **kwargs):
        seen.update({'args': args, 'key_stdin': kwargs.get('input')})
        return types.SimpleNamespace(returncode=0, stdout=b'release-mfa-key-valid\n')

    monkeypatch.setattr(helper.subprocess, 'run', validate)

    operation.verify_admin_mfa_key()

    assert seen['args'][:5] == ['runuser', '-u', 'nl', '--', helper.INTERPRETERS['vpn-admin']]
    assert seen['key_stdin'] == key.encode()
    assert key not in repr(seen['args'])


def test_full_release_mfa_check_rejects_missing_systemd_key_without_spawning(deployment, helper, monkeypatch, tmp_path):
    operation, _, _, _ = deployment
    env_file = tmp_path / 'backend.env'
    env_file.write_text('# no MFA key configured\n')
    monkeypatch.setattr(helper, 'SERVICE_ENV_FILE', env_file, raising=False)
    calls = []

    def spawn(args, **kwargs):
        calls.append(args)
        return types.SimpleNamespace(returncode=0, stdout=b'release-mfa-key-valid\n')

    monkeypatch.setattr(helper.subprocess, 'run', spawn)

    with pytest.raises(helper.Refused, match='Admin MFA encryption key missing or invalid'):
        operation.verify_admin_mfa_key()

    assert calls == []


def test_full_release_mfa_check_returns_a_safe_error(deployment, helper, monkeypatch, tmp_path):
    operation, _, _, _ = deployment
    operation.service_user = lambda: 'nl'
    marker = 'PRIVATE_MFA_KEY_SENTINEL'
    env_file = tmp_path / 'backend.env'
    env_file.write_text('ADMIN_MFA_ENCRYPTION_KEY=' + marker + '\n')
    monkeypatch.setattr(helper, 'SERVICE_ENV_FILE', env_file, raising=False)
    seen = {}

    def reject_key(args, **kwargs):
        seen.update({'args': args, 'key_stdin': kwargs.get('input')})
        return types.SimpleNamespace(returncode=1, stdout=marker.encode())

    monkeypatch.setattr(helper.subprocess, 'run', reject_key)

    with pytest.raises(helper.Refused, match='Admin MFA encryption key missing or invalid') as error:
        operation.verify_admin_mfa_key()
    assert marker not in str(error.value)
    assert seen['key_stdin'] == marker.encode()
    assert marker not in repr(seen['args'])


def test_full_dependency_rollback_removes_only_managed_overlay(deployment, helper, monkeypatch, tmp_path):
    operation, _, _, _ = deployment
    operation.scope = 'full-admin'
    operation.baseline = 'b' * 40
    operation.commit = 'a' * 40
    operation.backup = tmp_path / 'backup'
    operation.backup.mkdir()
    operation.dependency_overlay_packages = ['cryptography', 'httpcore', 'httpx']
    operation.dependency_overlay_installed = True
    operation.previous_dependency_versions = {
        'cryptography': '41.0.7', 'httpcore': None, 'httpx': None,
    }
    calls = []
    monkeypatch.setattr(operation, 'service_user', lambda: 'nl')
    monkeypatch.setattr(operation, 'dependency_status', lambda: {
        'cryptography': ('41.0.7', False), 'httpcore': (None, False), 'httpx': (None, False),
    }, raising=False)
    monkeypatch.setattr(helper, 'run', lambda args, timeout=30: calls.append(args) or b'')

    operation.rollback()

    assert not operation.dependency_overlay_installed
    assert calls and calls[0][-3:] == ['cryptography', 'httpcore', 'httpx']
    assert '--yes' in calls[0]
    assert '--break-system-packages' in calls[0]


def test_check_builds_runtime_only_manifest_without_mutation(deployment):
    operation, _, _, _ = deployment
    entries = operation.preflight()
    assert {entry['path'] for entry in entries} == {
        'uebot/bot.py', 'vpn-admin/app/entry.py', 'uebot/payments/new_bridge.py',
    }
    assert all(entry['needs_install'] for entry in entries)
    assert not operation.backups.exists()
    assert not (operation.runtime / 'uebot/payments/new_bridge.py').exists()


@pytest.mark.parametrize('failure', ['dirty', 'drift', 'collision', 'missing', 'deletion'])
def test_fail_closed_preflight_guards(deployment, helper, failure):
    operation, state, _, _ = deployment
    if failure == 'dirty':
        state['dirty'] = True
    elif failure == 'drift':
        (operation.runtime / 'uebot/bot.py').write_bytes(b'unrelated = 1\n')
    elif failure == 'collision':
        target = operation.runtime / 'uebot/payments/new_bridge.py'
        target.parent.mkdir()
        target.write_bytes(b'unrelated = 1\n')
    elif failure == 'missing':
        (operation.runtime / 'uebot/bot.py').unlink()
    else:
        state['changes'][0] = ('D', 'uebot/bot.py')
    with pytest.raises(helper.Refused):
        operation.preflight()
    assert not operation.backups.exists()


@pytest.mark.parametrize('path', ['uebot/../outside.py', '/uebot/module.py', 'uebot\\escape.py',
                                  'other/escape.py', 'uebot/.hidden/escape.py'])
def test_manifest_rejects_path_escapes(helper, path):
    with pytest.raises(helper.Refused):
        helper.relative(path)


@pytest.mark.parametrize('position', ['file', 'parent'])
def test_symlink_destination_is_refused(deployment, helper, monkeypatch, position):
    operation, _, _, _ = deployment
    destination = operation.runtime / ('uebot/bot.py' if position == 'file' else 'uebot')
    original = Path.is_symlink
    monkeypatch.setattr(Path, 'is_symlink', lambda path: path == destination or original(path))
    with pytest.raises(helper.Refused, match='Symlink'):
        operation.preflight()


def test_exact_new_file_supports_rerun_but_different_line_endings_collide(deployment, helper):
    operation, _, _, intended = deployment
    path = 'uebot/payments/new_bridge.py'
    target = operation.runtime / path
    target.parent.mkdir()
    target.write_bytes(intended[path])
    entries = operation.preflight()
    assert next(entry for entry in entries if entry['path'] == path)['needs_install'] is False
    target.write_bytes(intended[path].replace(b'\n', b'\r\n'))
    rerun = helper.Deployment(operation.repo, operation.runtime, operation.backups)
    rerun.git = operation.git
    with pytest.raises(helper.Refused, match='collision'):
        rerun.preflight()


def test_exact_backup_install_and_failure_rollback(deployment):
    operation, _, baseline, intended = deployment
    entries = operation.preflight()
    portable_install_modes(entries, operation.repo)
    old_metadata = {entry['path']: entry['metadata'].copy() for entry in entries if entry['old'] is not None}
    operation.make_backup()
    assert operation.backup.is_relative_to(operation.backups)
    assert (operation.backup / 'manifest.json').is_file()
    for path, data in baseline.items():
        assert (operation.backup / path).read_bytes() == data.replace(b'\n', b'\r\n')
    operation.install()
    for entry in entries:
        assert (operation.runtime / entry['path']).read_bytes() == intended[entry['path']]
    # A compile/restart/probe failure takes this same rollback path.
    operation.rollback()
    for path, data in baseline.items():
        target = operation.runtime / path
        assert target.read_bytes() == data.replace(b'\n', b'\r\n')
        assert stat.S_IMODE(target.stat().st_mode) == old_metadata[path]['mode']
        assert target.stat().st_mtime_ns == old_metadata[path]['mtime_ns']
    assert not (operation.runtime / 'uebot/payments/new_bridge.py').exists()
    assert not (operation.runtime / 'uebot/payments').exists()


def test_runtime_changed_after_preflight_is_not_installed(deployment, helper):
    operation, _, _, _ = deployment
    operation.preflight()
    (operation.runtime / 'uebot/bot.py').write_bytes(b'unrelated = 1\n')
    with pytest.raises(helper.Refused, match='after preflight'):
        operation.make_backup()


def test_runtime_metadata_changed_after_preflight_is_refused(deployment, helper):
    operation, _, _, _ = deployment
    operation.preflight()
    target = operation.runtime / 'uebot/bot.py'
    info = target.stat()
    os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns + 10_000_000))
    with pytest.raises(helper.Refused, match='after preflight'):
        operation.make_backup()


def test_rollback_refuses_to_overwrite_concurrent_external_change(deployment, helper):
    operation, _, _, _ = deployment
    portable_install_modes(operation.preflight(), operation.repo)
    operation.make_backup()
    operation.install()
    (operation.runtime / 'uebot/bot.py').write_bytes(b'external_change = 1\n')
    with pytest.raises(helper.Refused, match='Rollback incomplete'):
        operation.rollback()
    assert (operation.runtime / 'uebot/bot.py').read_bytes() == b'external_change = 1\n'


@pytest.mark.parametrize('phase', ['install', 'compile', 'recheck', 'restart', 'health'])
def test_failure_phase_persisted_before_exact_rollback(deployment, helper, monkeypatch, capsys, phase):
    operation, _, baseline, _ = deployment
    portable_install_modes(operation.preflight(), operation.repo)
    operation.make_backup()
    actual_install = operation.install
    actual_rollback = operation.rollback
    service_calls = {'restart': 0, 'health': 0}

    def failure():
        raise helper.Refused('git failed, exit=1')

    def partial_install():
        actual_install()
        failure()

    def rollback():
        manifest = json.loads((operation.backup / 'manifest.json').read_text())
        assert manifest['failure']['phase'] == phase
        actual_rollback()

    def restart():
        service_calls['restart'] += 1
        if phase == 'restart' and service_calls['restart'] == 1:
            failure()

    def health():
        service_calls['health'] += 1
        if phase == 'health' and service_calls['health'] == 1:
            failure()

    monkeypatch.setattr(operation, 'compile', failure if phase == 'compile' else lambda: None)
    monkeypatch.setattr(operation, 'rollback', rollback)
    if phase == 'install':
        monkeypatch.setattr(operation, 'install', partial_install)
    if phase == 'recheck':
        monkeypatch.setattr(operation, 'clean_checkout', failure)
    monkeypatch.setattr(helper, 'restart', restart)
    monkeypatch.setattr(helper, 'health', health)
    with pytest.raises(helper.Refused, match=f'failed at {phase}; exact files restored'):
        helper.apply_and_verify(operation)
    output = capsys.readouterr()
    assert f'Deployment failed at {phase}: git failed, exit=1' in output.err
    manifest = json.loads((operation.backup / 'manifest.json').read_text())
    assert manifest['failure'] == {'phase': phase, 'code': 'Refused', 'reason': 'git failed, exit=1'}
    assert manifest['rollback'] == {'status': 'completed'}
    for path, data in baseline.items():
        assert (operation.runtime / path).read_bytes() == data.replace(b'\n', b'\r\n')
    assert not (operation.runtime / 'uebot/payments/new_bridge.py').exists()


@pytest.mark.parametrize('refused', [False, True])
def test_failure_diagnostics_never_emit_unknown_upstream_text(deployment, helper, monkeypatch, capsys, refused):
    operation, _, _, _ = deployment
    portable_install_modes(operation.preflight(), operation.repo)
    operation.make_backup()
    marker = 'PRIVATE_TOKEN_and_UPSTREAM_STDERR'

    def failure():
        raise (helper.Refused(marker) if refused else RuntimeError(marker))

    monkeypatch.setattr(operation, 'compile', failure)
    monkeypatch.setattr(helper, 'restart', lambda: None)
    monkeypatch.setattr(helper, 'health', lambda: None)
    with pytest.raises(helper.Refused):
        helper.apply_and_verify(operation)
    output = capsys.readouterr()
    manifest_text = (operation.backup / 'manifest.json').read_text()
    assert marker not in output.out + output.err + manifest_text
    assert json.loads(manifest_text)['failure']['reason'] == ('Refused' if refused else 'RuntimeError')


def test_rollback_error_preserves_primary_phase_and_sanitizes_secondary_error(deployment, helper, monkeypatch, capsys):
    operation, _, _, _ = deployment
    portable_install_modes(operation.preflight(), operation.repo)
    operation.make_backup()

    def failed_compile():
        raise helper.Refused('compile uebot: python3.12 failed, exit=1')

    def failed_rollback():
        raise RuntimeError('PRIVATE_upstream_details')

    monkeypatch.setattr(operation, 'compile', failed_compile)
    monkeypatch.setattr(operation, 'rollback', failed_rollback)
    with pytest.raises(helper.Refused, match='failed at compile; rollback needs attention'):
        helper.apply_and_verify(operation)
    output = capsys.readouterr()
    manifest = json.loads((operation.backup / 'manifest.json').read_text())
    assert manifest['failure']['phase'] == 'compile'
    assert manifest['rollback'] == {'status': 'failed', 'phase': 'files',
                                    'code': 'RuntimeError', 'reason': 'RuntimeError'}
    assert 'PRIVATE_upstream_details' not in output.err


def test_restart_reports_service_and_preserves_bounded_timeout(helper, monkeypatch, capsys):
    calls = []

    def run(args, timeout):
        calls.append((args, timeout))

    monkeypatch.setattr(helper, 'run', run)
    helper.restart()
    assert calls == [(['systemctl', 'restart', 'uebot'], 45),
                     (['systemctl', 'restart', 'vpn-admin'], 45)]
    output = capsys.readouterr().out
    assert 'Restarting uebot, timeout=45s' in output
    assert 'Restarting vpn-admin, timeout=45s' in output


def test_health_failure_reports_final_safe_probe_status(helper, monkeypatch):
    class Response:
        def __init__(self, status):
            self.status = status

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def request_probe(request, timeout):
        assert timeout == 3
        return Response(200 if request.full_url.endswith('/health') else 403)

    monkeypatch.setattr(helper, 'service_active', lambda: None)
    monkeypatch.setattr(helper, 'urlopen', request_probe)
    monkeypatch.setattr(helper.time, 'sleep', lambda delay: None)
    with pytest.raises(helper.Refused) as error:
        helper.health()
    summary = helper.failure_summary(error.value)
    assert summary['reason'] == 'Bounded health checks failed: Health probe /api/tg/me expected HTTP 401, received 403'


def test_health_retries_transient_upstream_refusals_after_restart(helper, monkeypatch):
    class Response:
        def __init__(self, status):
            self.status = status

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    attempts = {'health': 0, 'sleep': 0}

    def request_probe(request, timeout):
        assert timeout == 3
        if request.full_url.endswith('/health'):
            attempts['health'] += 1
            return Response(502 if attempts['health'] <= 8 else 200)
        return Response(401)

    monkeypatch.setattr(helper, 'service_active', lambda: None)
    monkeypatch.setattr(helper, 'urlopen', request_probe)
    monkeypatch.setattr(helper.time, 'sleep', lambda delay: attempts.__setitem__('sleep', attempts['sleep'] + 1))

    helper.health()

    assert attempts == {'health': 9, 'sleep': 8}


def test_failure_manifest_write_error_does_not_prevent_rollback(deployment, helper, monkeypatch, capsys):
    operation, _, baseline, _ = deployment
    portable_install_modes(operation.preflight(), operation.repo)
    operation.make_backup()

    def failed_compile():
        raise helper.Refused('compile uebot: python3.12 failed, exit=1')

    def write_failure():
        raise PermissionError('PRIVATE_path_or_stderr')

    monkeypatch.setattr(operation, 'compile', failed_compile)
    monkeypatch.setattr(operation, 'save_manifest', write_failure)
    monkeypatch.setattr(helper, 'restart', lambda: None)
    monkeypatch.setattr(helper, 'health', lambda: None)
    with pytest.raises(helper.Refused, match='exact files restored'):
        helper.apply_and_verify(operation)
    output = capsys.readouterr()
    assert 'Failure metadata could not be saved (PermissionError)' in output.err
    assert 'PRIVATE_path_or_stderr' not in output.err
    for path, data in baseline.items():
        assert (operation.runtime / path).read_bytes() == data.replace(b'\n', b'\r\n')
