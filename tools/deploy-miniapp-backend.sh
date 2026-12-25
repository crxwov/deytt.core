#!/usr/bin/env bash
# Scoped backend/admin delivery from committed main; --check/--dry-run never writes.
set -euo pipefail
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
exec sudo -n /usr/bin/python3.12 -I - "$repo" "$@" <<'PY'
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

SOURCE_ROOT = Path('/home/deploy/site-connect-delivery')
RUNTIME_ROOT = Path('/opt/deyttvpn')
BACKUP_ROOT = Path('/home/deploy/.deploy-backups')
SERVICE_ENV_FILE = Path('/etc/deytt-openflux/backend.env')
BASELINE = '4780b05'
OPENFLUX_BASELINE = 'd27acd1'
FULL_ADMIN_BASELINE = '478a05b'
RELEASE_CRYPTOGRAPHY = 'cryptography>=42,<47'
RELEASE_DEPENDENCIES = (
    ('cryptography', RELEASE_CRYPTOGRAPHY),
    ('httpcore', 'httpcore==1.0.9'),
    ('httpx', 'httpx==0.28.1'),
)
RELEASE_DEPENDENCY_VERSIONS = {'httpcore': '1.0.9', 'httpx': '0.28.1'}
# Exact production-only app-device files reviewed and preserved in the release.
APPROVED_RUNTIME_BASELINES = {
    'vpn-admin/app/openflux.py': frozenset(('902eafa1fc1d1fdce8cd6353418fe42e7609fe8fbf11056ff0fb49e9e1e59e34',)),
    'vpn-admin/app/routers/_shared/app_devices.py': frozenset(('1623ec73c3c13346888d7df7c271ca5ba2cb58c6e32b3361d49e1175966db583',)),
    'vpn-admin/app/routers/subscriptions.py': frozenset(('4917d0b9f926d1c20b2c5a94616393cdd28f29e3f7d149c69f705c7cd82577a3',)),
}
OPENFLUX_PATHS = frozenset((
    'vpn-admin/main.py', 'vpn-admin/app/openflux.py',
    'vpn-admin/app/routers/subscriptions.py', 'vpn-admin/app/routers/tg/session.py',
))
# shortcut: scope includes whole payment modules; split path filters if unrelated edits land there.
PAYMENT_PATHS = frozenset((
    'uebot/handlers/_subscription/helpers.py',
    'uebot/handlers/_subscription/stars.py',
    'uebot/handlers/_subscription/platega.py',
))
# Both live MainPID executables were verified before preparing this delivery.
INTERPRETERS = {'uebot': '/usr/bin/python3.12', 'vpn-admin': '/usr/bin/python3.12'}
SERVICES = ('uebot', 'vpn-admin')
PROBES = (('https://deytt.space/health', 200), ('https://deytt.space/api/tg/me', 401))
HEALTH_ATTEMPTS = 30
HEALTH_TIMEOUT_SECONDS = 45
HEALTH_PROBE_TIMEOUT_SECONDS = 3


class Refused(RuntimeError):
    pass


def failure_summary(error):
    """Only our generated diagnostics are printable; upstream text is excluded."""
    if not isinstance(error, Refused):
        return {'code': type(error).__name__, 'reason': type(error).__name__}
    message = str(error)
    patterns = (
        r'(?:compile (?:uebot|vpn-admin): |restart (?:uebot|vpn-admin): )?'
        r'(?:git|systemctl|python3\.12) (?:timed out|failed, exit=-?\d+)',
        r'Source (?:checkout must be clean|checkout must be on main|commit changed during deployment)',
        r'Unexpected Git checkout root',
        r'(?:Runtime changed before install|Installed file verification failed): '
        r'(?:uebot|vpn-admin)/[A-Za-z0-9_./-]+',
        r'Health probe /[A-Za-z0-9_/-]* expected HTTP \d{3}, received \d{3}',
        r'Bounded health checks failed(?:: (?:'
        r'Health probe /[A-Za-z0-9_/-]* expected HTTP \d{3}, received \d{3}|'
        r'systemctl (?:timed out|failed, exit=-?\d+)|[A-Za-z]+Error))?',
        r'Deployment interrupted',
        r'Admin MFA (?:configuration check timed out|encryption key missing or invalid)',
        r'(?:Invalid vpn-admin service user|Existing user-site runtime dependency prevents safe upgrade|'
        r'Release dependency (?:status check|installation|verification|rollback verification) failed)',
    )
    return {'code': 'Refused', 'reason': message if any(re.fullmatch(p, message) for p in patterns) else 'Refused'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git_blob_sha(data):
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


def cryptography_supported(version):
    match = re.match(r'^(\d+)\.', str(version or ''))
    return bool(match and 42 <= int(match.group(1)) < 47)


def normalized(data):
    return data.replace(b'\r\n', b'\n')


def run(args, timeout=30):
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise Refused(f'{Path(args[0]).name} timed out') from None
    if result.returncode:
        raise Refused(f'{Path(args[0]).name} failed, exit={result.returncode}')
    return result.stdout


def safe_root(root):
    root = Path(root).absolute()
    for item in (root, *root.parents):
        if item.is_symlink():
            raise Refused(f'Symlink directory refused: {item}')
    if not root.is_dir() or root.resolve() != root:
        raise Refused(f'Invalid root: {root}')
    return root


def relative(path):
    if '\\' in path or path.startswith('/'):
        raise Refused('Invalid runtime path')
    parts = PurePosixPath(path).parts
    if not parts or parts[0] not in ('uebot', 'vpn-admin'):
        raise Refused('Invalid runtime module root')
    if any(part in ('.', '..') or not re.fullmatch(r'[A-Za-z0-9_.-]+', part)
           or part.startswith('.') for part in parts):
        raise Refused('Invalid runtime path component')
    return parts


def child(root, path):
    candidate = root.joinpath(*relative(path))
    for item in (candidate, *candidate.parents):
        if item == root:
            break
        if item.is_symlink():
            raise Refused(f'Symlink runtime/source path refused: {path}')
    if not candidate.resolve().is_relative_to(root):
        raise Refused(f'Path escaped root: {path}')
    return candidate


def read_file(path):
    descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(descriptor, 'rb') as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            raise Refused(f'Non-regular file refused: {path}')
        return stream.read(), metadata


def metadata_dict(info):
    return {'uid': info.st_uid, 'gid': info.st_gid, 'mode': stat.S_IMODE(info.st_mode),
            'atime_ns': info.st_atime_ns, 'mtime_ns': info.st_mtime_ns}


def atomic_file(path, data, metadata, restore_time=False):
    descriptor, temporary = tempfile.mkstemp(prefix='.miniapp-backend-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            if hasattr(os, 'fchown'):
                os.fchown(stream.fileno(), metadata['uid'], metadata['gid'])
            if hasattr(os, 'fchmod'):
                os.fchmod(stream.fileno(), metadata['mode'])
            else:
                os.chmod(temporary, metadata['mode'])
        if restore_time:
            os.utime(temporary, ns=(metadata['atime_ns'], metadata['mtime_ns']))
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class Deployment:
    def __init__(self, repo=SOURCE_ROOT, runtime=RUNTIME_ROOT, backups=BACKUP_ROOT, *, scope=None):
        if scope not in (None, 'openflux', 'payments', 'full-admin'):
            raise Refused('Unknown deployment scope')
        self.scope = scope
        self.baseline_ref = (OPENFLUX_BASELINE if scope == 'openflux' else
                             FULL_ADMIN_BASELINE if scope == 'full-admin' else BASELINE)
        self.repo, self.runtime, self.backups = Path(repo), Path(runtime), Path(backups)
        self.entries, self.applied, self.created_dirs = [], [], []
        self.known_blobs = {}
        self.dependency_overlay_installed = False
        self.dependency_overlay_packages = []
        self.previous_dependency_versions = {}
        self.dependency_overlay_status_unknown = False
        self.backup = None
        self.failure, self.rollback_status = None, None

    def git(self, *args):
        # sudo runs as root while the fixed canonical checkout belongs to nl.
        # Trust only this validated path for this invocation, never globally.
        return run(['git', '-c', f'safe.directory={self.repo}', '-C', str(self.repo), *args])

    def clean_checkout(self):
        if self.git('status', '--porcelain', '--untracked-files=all', '-z'):
            raise Refused('Source checkout must be clean')
        if Path(self.git('rev-parse', '--show-toplevel').decode().strip()).resolve() != self.repo:
            raise Refused('Unexpected Git checkout root')
        if self.git('branch', '--show-current').decode().strip() != 'main':
            raise Refused('Source checkout must be on main')

    def service_user(self):
        user = run(['systemctl', 'show', 'vpn-admin.service', '--property=User', '--value']).decode().strip()
        if not user:
            user = 'root'
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', user):
            raise Refused('Invalid vpn-admin service user')
        return user

    def dependency_status(self):
        script = '''import importlib.metadata as m, json, pathlib, site
user = pathlib.Path(site.getusersitepackages()).resolve()
status = {}
for name in ("cryptography", "httpcore", "httpx"):
    try:
        distribution = m.distribution(name)
    except m.PackageNotFoundError:
        status[name] = [None, False]
    else:
        root = pathlib.Path(distribution.locate_file("")).resolve()
        status[name] = [distribution.version, root.is_relative_to(user)]
print(json.dumps(status, sort_keys=True))
'''
        output = run(['runuser', '-u', self.service_user(), '--', INTERPRETERS['vpn-admin'], '-c', script],
                     timeout=10).decode()
        try:
            status = json.loads(output)
            if set(status) != {name for name, _ in RELEASE_DEPENDENCIES}:
                raise ValueError
            if any(not isinstance(value, list) or len(value) != 2
                   or (value[0] is not None and not isinstance(value[0], str))
                   or not isinstance(value[1], bool) for value in status.values()):
                raise ValueError
        except (TypeError, ValueError):
            raise Refused('Release dependency status check failed') from None
        return {name: tuple(status[name]) for name, _ in RELEASE_DEPENDENCIES}

    @staticmethod
    def dependency_supported(name, version):
        return cryptography_supported(version) if name == 'cryptography' else (
            version == RELEASE_DEPENDENCY_VERSIONS[name]
        )

    def dependencies_needed(self, status):
        return [name for name, _ in RELEASE_DEPENDENCIES
                if not self.dependency_supported(name, status[name][0])]

    def verify_admin_mfa_key(self):
        try:
            lines = SERVICE_ENV_FILE.read_text(encoding='utf-8').splitlines()
        except OSError:
            lines = []
        key = ''
        for line in lines:
            name, separator, value = line.strip().partition('=')
            if separator and name == 'ADMIN_MFA_ENCRYPTION_KEY':
                key = value.strip()
                if len(key) > 1 and key[0] == key[-1] and key[0] in ('"', "'"):
                    key = key[1:-1]
        if not key:
            raise Refused('Admin MFA encryption key missing or invalid')
        script = ('import sys; from cryptography.fernet import Fernet; '
                  'Fernet(sys.stdin.buffer.read().strip()); print("release-mfa-key-valid")')
        try:
            result = subprocess.run(
                ['runuser', '-u', self.service_user(), '--', INTERPRETERS['vpn-admin'], '-c', script],
                input=key.encode('ascii'), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=15, check=False,
            )
        except UnicodeEncodeError:
            raise Refused('Admin MFA encryption key missing or invalid') from None
        except subprocess.TimeoutExpired:
            raise Refused('Admin MFA configuration check timed out') from None
        if result.returncode or b'release-mfa-key-valid' not in result.stdout.splitlines():
            raise Refused('Admin MFA encryption key missing or invalid')

    def install_dependencies(self):
        if self.scope != 'full-admin':
            return
        status = self.dependency_status()
        needed = self.dependencies_needed(status)
        if not needed:
            return
        if any(status[name][1] for name in needed):
            raise Refused('Existing user-site runtime dependency prevents safe upgrade')
        self.previous_dependency_versions = {name: status[name][0] for name in needed}
        # Explicit pins keep the rollback overlay limited to recorded packages.
        command = ['runuser', '-u', self.service_user(), '--', INTERPRETERS['vpn-admin'], '-m', 'pip',
                   'install', '--user', '--break-system-packages', '--upgrade', '--no-deps', '--only-binary=:all:',
                   '--disable-pip-version-check', '--no-input',
                   *(spec for name, spec in RELEASE_DEPENDENCIES if name in needed)]
        try:
            run(command, timeout=120)
        except Refused:
            try:
                status = self.dependency_status()
                self.dependency_overlay_packages = [name for name in needed if status[name][1]]
                self.dependency_overlay_installed = bool(self.dependency_overlay_packages)
                if self.dependency_overlay_installed:
                    self.save_manifest()
            except Exception:
                self.dependency_overlay_status_unknown = True
                self.save_manifest()
            raise Refused('Release dependency installation failed') from None
        try:
            status = self.dependency_status()
        except Refused:
            self.dependency_overlay_status_unknown = True
            self.save_manifest()
            raise
        self.dependency_overlay_packages = [name for name in needed if status[name][1]]
        self.dependency_overlay_installed = bool(self.dependency_overlay_packages)
        self.save_manifest()
        if any(not status[name][1] or not self.dependency_supported(name, status[name][0]) for name in needed):
            raise Refused('Release dependency verification failed')

    def runtime_module(self, path):
        if path in ('uebot/requirements.txt', 'vpn-admin/requirements.txt'):
            return True
        if path.startswith('uebot/'):
            return path.endswith('.py')
        if path.startswith('vpn-admin/'):
            return path.endswith('.py') or (
                path.startswith('vpn-admin/templates/') and path.endswith('.html')
            ) or (
                path.startswith('vpn-admin/static/') and Path(path).suffix in ('.css', '.js')
            )
        return False

    def known_runtime_version(self, path, data):
        if path not in self.known_blobs:
            output = self.git('rev-list', '--objects', self.commit, self.baseline_ref, '--', path).decode().splitlines()
            self.known_blobs[path] = {
                parts[0] for line in output if len(parts := line.split(' ', 1)) == 2 and parts[1] == path
            }
        return (git_blob_sha(normalized(data)) in self.known_blobs[path]
                or sha(normalized(data)) in APPROVED_RUNTIME_BASELINES.get(path, ()))

    def preflight(self):
        self.repo, self.runtime = safe_root(self.repo), safe_root(self.runtime)
        self.clean_checkout()
        self.commit = self.git('rev-parse', 'HEAD').decode().strip()
        self.baseline = self.git('rev-parse', '--verify', f'{self.baseline_ref}^{{commit}}').decode().strip()
        self.git('merge-base', '--is-ancestor', self.baseline, self.commit)
        fields = self.git('diff', '--name-status', '--no-renames', '-z', self.baseline,
                          self.commit, '--', 'uebot/', 'vpn-admin/').decode().split('\0')
        fields = fields[:-1] if fields[-1] == '' else fields
        if len(fields) % 2:
            raise Refused('Invalid committed change manifest')
        for status, path in zip(fields[::2], fields[1::2]):
            if path in ('vpn-admin/.env.example', 'uebot/.env.example'):
                continue
            parts = relative(path)
            if self.scope == 'openflux' and path not in OPENFLUX_PATHS:
                continue
            if self.scope == 'payments' and path not in PAYMENT_PATHS:
                continue
            if 'tests' in parts or '__pycache__' in parts or parts[-1].startswith('test_'):
                continue
            if self.scope == 'full-admin':
                if not self.runtime_module(path):
                    continue
            elif not path.endswith('.py'):
                continue
            if status not in ('M', 'A', 'D') or (status == 'D' and self.scope != 'full-admin'):
                raise Refused(f'Runtime deletions/renames are unsupported: {path}')
            intended = None
            if status != 'D':
                source = child(self.repo, path)
                source_data, _ = read_file(source)
                intended = normalized(self.git('show', f'{self.commit}:{path}'))
                if normalized(source_data) != intended:
                    raise Refused(f'Checkout bytes disagree with commit: {path}')
                if path.endswith('.py'):
                    try:
                        compile(intended, path, 'exec')
                    except SyntaxError:
                        raise Refused(f'Committed source syntax is invalid: {path}') from None
            target = child(self.runtime, path)
            exists = target.exists()
            if status == 'M' and not exists:
                raise Refused(f'Baseline runtime file missing: {path}')
            old, info = read_file(target) if exists else (None, None)
            if self.scope == 'full-admin' and old is not None:
                if not self.known_runtime_version(path, old):
                    raise Refused(f'Runtime baseline drift: {path}')
            elif status == 'M':
                baseline = normalized(self.git('show', f'{self.baseline}:{path}'))
                if normalized(old) not in (baseline, intended):
                    raise Refused(f'Runtime baseline drift: {path}')
            elif exists and old != intended:
                raise Refused(f'New-file collision: {path}')
            parent = target.parent
            while not parent.exists():
                parent = parent.parent
            fallback = metadata_dict(parent.stat())
            fallback['mode'] = 0o644
            self.entries.append({'path': path, 'intended': intended, 'old': old,
                                 'metadata': metadata_dict(info) if info else fallback,
                                 'needs_install': old != intended})
        return self.entries

    def manifest(self):
        return {'baseline': self.baseline, 'commit': self.commit,
                'failure': self.failure, 'rollback': self.rollback_status,
                'dependency_overlay_installed': self.dependency_overlay_installed,
                'dependency_overlay_packages': self.dependency_overlay_packages,
                'previous_dependency_versions': self.previous_dependency_versions,
                'dependency_overlay_status_unknown': self.dependency_overlay_status_unknown,
                'created_directories': self.created_dirs,
                'files': [{'path': e['path'], 'existed': e['old'] is not None,
                           'old_sha256': sha(e['old']) if e['old'] is not None else None,
                           'intended_sha256': sha(e['intended']) if e['intended'] is not None else None,
                           'metadata': e['metadata']}
                          for e in self.entries]}

    def unchanged(self, entry, target):
        if not target.exists():
            return entry['old'] is None
        current, info = read_file(target)
        return current == entry['old'] and all(
            metadata_dict(info)[field] == entry['metadata'][field]
            for field in ('uid', 'gid', 'mode', 'mtime_ns')
        )

    def save_manifest(self):
        path = self.backup / 'manifest.json'
        data = json.dumps(self.manifest(), indent=2).encode() + b'\n'
        atomic_file(path, data, {'uid': os.getuid() if hasattr(os, 'getuid') else 0,
                                'gid': os.getgid() if hasattr(os, 'getgid') else 0, 'mode': 0o600})

    def make_backup(self):
        self.clean_checkout()
        if self.git('rev-parse', 'HEAD').decode().strip() != self.commit:
            raise Refused('Source commit changed after preflight')
        safe_root(self.backups.parent)
        if self.backups.is_symlink():
            raise Refused('Symlink backup root refused')
        self.backups.mkdir(mode=0o700, exist_ok=True)
        safe_root(self.backups)
        self.backup = Path(tempfile.mkdtemp(
            prefix='miniapp-backend-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-'),
            dir=self.backups))
        for entry in self.entries:
            target = child(self.runtime, entry['path'])
            if not self.unchanged(entry, target):
                raise Refused(f'Runtime changed after preflight: {entry["path"]}')
            if entry['old'] is not None:
                destination = child(self.backup, entry['path'])
                destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                atomic_file(destination, entry['old'], entry['metadata'], restore_time=True)
                if read_file(destination)[0] != entry['old']:
                    raise Refused('Backup verification failed')
        self.save_manifest()

    def install(self):
        for entry in self.entries:
            if not entry['needs_install']:
                continue
            target = child(self.runtime, entry['path'])
            if not self.unchanged(entry, target):
                raise Refused(f'Runtime changed before install: {entry["path"]}')
            missing = []
            parent = target.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for directory in reversed(missing):
                owner = directory.parent.stat()
                directory.mkdir(mode=stat.S_IMODE(owner.st_mode))
                if hasattr(os, 'chown'):
                    os.chown(directory, owner.st_uid, owner.st_gid)
                self.created_dirs.append(directory.relative_to(self.runtime).as_posix())
                self.save_manifest()
            self.applied.append(entry)
            if entry['intended'] is None:
                target.unlink()
                if target.exists():
                    raise Refused(f'Installed file verification failed: {entry["path"]}')
                continue
            atomic_file(target, entry['intended'], entry['metadata'])
            actual, info = read_file(target)
            if actual != entry['intended'] or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (
                entry['metadata']['uid'], entry['metadata']['gid'], entry['metadata']['mode']
            ):
                raise Refused(f'Installed file verification failed: {entry["path"]}')

    def compile(self):
        script = ('import pathlib,py_compile,sys,tempfile; '
                  'folder=tempfile.TemporaryDirectory(prefix="miniapp-backend-compile-"); '
                  '[py_compile.compile(p,cfile=str(pathlib.Path(folder.name)/str(i)),doraise=True) '
                  'for i,p in enumerate(sys.argv[1:])]; folder.cleanup()')
        for component, interpreter in INTERPRETERS.items():
            paths = [str(child(self.runtime, e['path'])) for e in self.entries
                     if relative(e['path'])[0] == component and e['path'].endswith('.py')
                     and e['intended'] is not None]
            if paths:
                print(f'Compiling {component}: {len(paths)} modules, timeout=45s', flush=True)
                try:
                    run([interpreter, '-I', '-c', script, *paths], timeout=45)
                except Refused as error:
                    raise Refused(f'compile {component}: {error}') from None

    def rollback(self):
        failures = []
        for entry in reversed(self.applied):
            try:
                target = child(self.runtime, entry['path'])
                current = read_file(target)[0] if target.exists() else None
                if current not in (entry['old'], entry['intended']):
                    raise Refused('Runtime changed during deployment')
                if entry['old'] is None:
                    if current is not None:
                        target.unlink()
                else:
                    backup = child(self.backup, entry['path'])
                    old, _ = read_file(backup)
                    if old != entry['old']:
                        raise Refused('Backup bytes changed')
                    atomic_file(target, old, entry['metadata'], restore_time=True)
                    restored, info = read_file(target)
                    if restored != old or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (
                        entry['metadata']['uid'], entry['metadata']['gid'], entry['metadata']['mode']
                    ):
                        raise Refused('Restored file verification failed')
            except Exception:
                failures.append(entry['path'])
        for path in reversed(self.created_dirs):
            try:
                child(self.runtime, path).rmdir()
            except Exception:
                failures.append(path)
        if self.dependency_overlay_status_unknown:
            failures.append('runtime dependency overlay status')
        elif self.dependency_overlay_packages:
            try:
                run(['runuser', '-u', self.service_user(), '--', INTERPRETERS['vpn-admin'], '-m', 'pip',
                     'uninstall', '--break-system-packages', '--yes', *self.dependency_overlay_packages], timeout=60)
                status = self.dependency_status()
                if any(status[name][1] or status[name][0] != self.previous_dependency_versions[name]
                       for name in self.dependency_overlay_packages):
                    raise Refused('Release dependency rollback verification failed')
                self.dependency_overlay_installed = False
                self.dependency_overlay_packages = []
                self.save_manifest()
            except Exception:
                failures.append('runtime dependency user-site overlay')
        if failures:
            raise Refused('Rollback incomplete for: ' + ', '.join(failures))


def service_active():
    for service in SERVICES:
        run(['systemctl', 'is-active', '--quiet', service], timeout=5)


def restart():
    for service in SERVICES:
        started = time.monotonic()
        print(f'Restarting {service}, timeout=45s', flush=True)
        try:
            run(['systemctl', 'restart', service], timeout=45)
        except Refused as error:
            raise Refused(f'restart {service}: {error}') from None
        print(f'Restarted {service} in {time.monotonic() - started:.1f}s', flush=True)


def health():
    deadline = time.monotonic() + HEALTH_TIMEOUT_SECONDS
    last_error = TimeoutError()
    for attempt in range(HEALTH_ATTEMPTS):
        try:
            if time.monotonic() >= deadline:
                break
            service_active()
            for url, expected in PROBES:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                request = Request(url, headers={'Cache-Control': 'no-cache'})
                try:
                    with urlopen(request, timeout=min(HEALTH_PROBE_TIMEOUT_SECONDS, remaining)) as response:
                        code = response.status
                except HTTPError as response:
                    code = response.code
                if code != expected:
                    path = '/health' if url == PROBES[0][0] else '/api/tg/me'
                    raise Refused(f'Health probe {path} expected HTTP {expected}, received {code}')
            return
        except (Refused, URLError, TimeoutError, OSError) as error:
            last_error = error
            remaining = deadline - time.monotonic()
            if attempt + 1 == HEALTH_ATTEMPTS or remaining <= 0:
                break
            time.sleep(min(1, remaining))
    reason = failure_summary(last_error)['reason']
    raise Refused(f'Bounded health checks failed: {reason}') from None


def persist_diagnostics(deployment):
    try:
        deployment.save_manifest()
    except Exception as error:
        print(f'Failure metadata could not be saved ({type(error).__name__})', file=sys.stderr, flush=True)


def apply_and_verify(deployment):
    phase = 'dependencies'
    try:
        print(f'Deployment phase: {phase}', flush=True)
        deployment.install_dependencies()
        phase = 'install'
        print(f'Deployment phase: {phase}', flush=True)
        deployment.install()
        phase = 'compile'
        print(f'Deployment phase: {phase}', flush=True)
        deployment.compile()
        phase = 'recheck'
        print(f'Deployment phase: {phase}', flush=True)
        deployment.clean_checkout()
        if deployment.git('rev-parse', 'HEAD').decode().strip() != deployment.commit:
            raise Refused('Source commit changed during deployment')
        phase = 'restart'
        print(f'Deployment phase: {phase}', flush=True)
        restart()
        phase = 'health'
        print(f'Deployment phase: {phase}', flush=True)
        health()
    except BaseException as error:
        summary = failure_summary(error)
        deployment.failure = {'phase': phase, **summary}
        print(f'Deployment failed at {phase}: {summary["reason"]}', file=sys.stderr, flush=True)
        persist_diagnostics(deployment)
        rollback_phase = 'files'
        try:
            print(f'Rollback phase: {rollback_phase}', flush=True)
            deployment.rollback()
            rollback_phase = 'restart'
            print(f'Rollback phase: {rollback_phase}', flush=True)
            restart()
            rollback_phase = 'health'
            print(f'Rollback phase: {rollback_phase}', flush=True)
            health()
        except BaseException as rollback_error:
            rollback_summary = failure_summary(rollback_error)
            deployment.rollback_status = {'status': 'failed', 'phase': rollback_phase, **rollback_summary}
            print(f'Rollback failed at {rollback_phase}: {rollback_summary["reason"]}', file=sys.stderr, flush=True)
            persist_diagnostics(deployment)
            raise Refused(f'Deployment failed at {phase}; rollback needs attention: {deployment.backup}') from None
        deployment.rollback_status = {'status': 'completed'}
        persist_diagnostics(deployment)
        raise Refused(f'Deployment failed at {phase}; exact files restored: {deployment.backup}') from None


def main():
    global SERVICES
    if len(sys.argv) < 2 or Path(sys.argv[1]) != SOURCE_ROOT:
        raise Refused('Run only from the canonical server checkout')
    flags = sys.argv[2:]
    if any(flag not in ('--check', '--dry-run', '--openflux', '--payments', '--full-admin') for flag in flags):
        raise Refused('Usage: deploy-miniapp-backend.sh [--openflux|--payments|--full-admin] [--check|--dry-run]')
    scopes = [flag for flag in flags if flag in ('--openflux', '--payments', '--full-admin')]
    if len(scopes) > 1:
        raise Refused('Choose only one deployment scope')
    if os.geteuid() != 0:
        raise Refused('Root privileges are required through sudo -n')
    scope = 'openflux' if '--openflux' in flags else 'payments' if '--payments' in flags else 'full-admin' if '--full-admin' in flags else None
    if scope == 'openflux':
        SERVICES = ('vpn-admin',)
    elif scope == 'payments':
        SERVICES = ('uebot',)
    deployment = Deployment(scope=scope)
    # A directory lock creates no runtime files and serializes this delivery
    # script; per-file byte guards also catch changes from other writers.
    import fcntl
    lock_fd = os.open(safe_root(RUNTIME_ROOT), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(lock_fd)
        raise Refused('Another scoped backend deployment is running') from None
    entries = deployment.preflight()
    service_active()
    for interpreter in set(INTERPRETERS.values()):
        if not Path(interpreter).is_file() or not os.access(interpreter, os.X_OK):
            raise Refused('Verified runtime interpreter is unavailable')
    dependency_needed = False
    if scope == 'full-admin':
        status = deployment.dependency_status()
        dependency_needed = bool(deployment.dependencies_needed(status))
        for name, _ in RELEASE_DEPENDENCIES:
            version = status[name][0]
            print(name + ' ' + (version or 'missing') +
                  ('; user-site upgrade required' if not deployment.dependency_supported(name, version)
                   else '; requirement satisfied'))
    print(f'Validated {len(entries)} runtime files at {deployment.commit[:12]} against {deployment.baseline_ref}')
    for entry in entries:
        print(('install ' if entry['needs_install'] else 'current ') + entry['path'])
    if '--check' in flags or '--dry-run' in flags:
        print('Check only: no files, backups or services changed')
        return
    if scope == 'full-admin':
        deployment.verify_admin_mfa_key()
    if not any(entry['needs_install'] for entry in entries) and not dependency_needed:
        health()
        print('Backend already current; no install or restart required')
        return
    deployment.make_backup()
    print(f'Exact rollback backup: {deployment.backup}')
    apply_and_verify(deployment)
    print(f'Backend deployed: {deployment.commit[:12]}; backup: {deployment.backup}')


def interrupted(signum, frame):
    raise Refused('Deployment interrupted')


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        main()
    except Refused as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print(f'Deployment refused ({type(error).__name__})', file=sys.stderr)
        sys.exit(1)
PY
