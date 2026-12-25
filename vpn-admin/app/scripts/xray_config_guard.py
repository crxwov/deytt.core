#!/usr/bin/env python3
"""Validate and activate exact Xray config bytes with serialized rollback.

Standalone stdlib CLI: stdout is one sanitized JSON result; child output is
never forwarded. Runtime identity and routing are not modified by this guard.
Service-active checks do not prove data-plane reachability or exit country;
callers must run their routing and connection probes after deployment.
"""

import argparse
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import tempfile
import time


XRAY_BINARY = "/usr/local/bin/xray"
XRAY_SERVICE = "xray.service"
LTE_SERVICE = "deytt-personal-lte.service"
API_SOCKETS = {
    "host": "/run/deytt-xray-api/handler.sock",
    "docker": "/tmp/deytt-xray-handler.sock",
    "lte": "/run/deytt-personal-lte/handler.sock",
}
HOST_CONFIG_GROUP = "xray-config"
DOCKER_CONFIG_GID = 65532
DOCKER_COMPOSE_DIRECTORY = Path("/opt/deytt-edge")
LOCK_TIMEOUT_SECONDS = 5
COMMAND_TIMEOUT_SECONDS = 10
STABILITY_TIMEOUT_SECONDS = 10
STABILITY_WINDOW_SECONDS = 2
POLL_INTERVAL_SECONDS = 0.25
MAX_CONFIG_BYTES = 16 * 1024 * 1024


class GuardError(Exception):
    """A fixed diagnostic code, never runtime output or config contents."""


def _result(ok, changed=False, error="", rollback="not_needed"):
    return {"ok": ok, "changed": changed, "error": error, "rollback": rollback}


def _run(args, *, capture=False, cwd=None, payload=None):
    try:
        return subprocess.run(
            args, cwd=cwd, **({"stdin": subprocess.DEVNULL} if payload is None else {"input": payload}),
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, text=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        raise GuardError("runtime_command_failed") from None


class Runtime:
    def __init__(self, mode):
        if mode not in API_SOCKETS:
            raise GuardError("invalid_mode")
        self.mode = mode
        self.service = LTE_SERVICE if mode == "lte" else XRAY_SERVICE

    def config_gid(self):
        if self.mode == "docker":
            return DOCKER_CONFIG_GID
        if self.mode == "lte":
            return 0
        import grp
        try:
            return grp.getgrnam(HOST_CONFIG_GROUP).gr_gid
        except KeyError:
            raise GuardError("config_group_missing") from None

    def _compose(self, *args, capture=False, payload=None):
        return _run(
            ["docker", "compose", "--env-file", ".env", "-f", "docker-compose.yml", *args],
            capture=capture, cwd=DOCKER_COMPOSE_DIRECTORY, payload=payload,
        )

    def _service_identity(self):
        import grp
        import pwd

        response = _run([
            "systemctl", "show", self.service,
            "--property=User", "--property=Group",
            "--property=SupplementaryGroups", "--property=DynamicUser",
        ], capture=True)
        if response.returncode:
            raise GuardError("service_identity_unavailable")
        properties = dict(
            line.split("=", 1) for line in response.stdout.splitlines() if "=" in line
        )
        if properties.get("DynamicUser", "no") != "no":
            raise GuardError("unsupported_dynamic_identity")
        if not {"User", "Group", "SupplementaryGroups"}.issubset(properties):
            raise GuardError("service_identity_unavailable")
        username = properties["User"] or "root"
        groupname = properties["Group"]
        try:
            account = pwd.getpwuid(int(username)) if username.isdecimal() else pwd.getpwnam(username)
            if groupname:
                primary_gid = int(groupname) if groupname.isdecimal() else grp.getgrnam(groupname).gr_gid
            else:
                primary_gid = account.pw_gid
            groups = set(os.getgrouplist(account.pw_name, primary_gid))
            for name in properties["SupplementaryGroups"].split():
                groups.add(int(name) if name.isdecimal() else grp.getgrnam(name).gr_gid)
        except (KeyError, ValueError, OSError):
            raise GuardError("service_identity_unavailable") from None
        return account.pw_uid, primary_gid, sorted(groups)

    def validate(self, staged):
        if self.mode == "docker":
            # Compose supplies the real image user and certificate mounts.
            response = self._compose(
                "run", "--rm", "--no-deps", "xray", "run", "-test",
                "-config", f"/etc/xray/{staged.name}",
            )
        else:
            uid, gid, groups = self._service_identity()
            response = _run([
                "setpriv", f"--reuid={uid}", f"--regid={gid}",
                f"--groups={','.join(str(value) for value in groups)}",
                "--no-new-privs", "--", XRAY_BINARY,
                "run", "-test", "-config", str(staged),
            ])
        if response.returncode:
            raise GuardError("validation_failed")

    def restart(self):
        if self.mode == "docker":
            response = self._compose("restart", "xray")
        else:
            response = _run(["systemctl", "restart", self.service])
        if response.returncode:
            raise GuardError("restart_failed")

    def is_active(self):
        if self.mode == "docker":
            response = self._compose("ps", "--services", "--status", "running", capture=True)
            return response.returncode == 0 and "xray" in response.stdout.splitlines()
        return _run(["systemctl", "is-active", "--quiet", self.service]).returncode == 0

    def api(self, command, *args, payload=None):
        endpoint = f"--server=unix://{API_SOCKETS[self.mode]}"
        argv = ["api", command, endpoint, *args]
        if self.mode == "docker":
            response = self._compose("exec", "-T", "xray", "xray", *argv, capture=True, payload=payload)
        else:
            response = _run([XRAY_BINARY, *argv], capture=True, payload=payload)
        if response.returncode:
            raise GuardError("account_api_failed")
        return response.stdout


def with_account_api(config, mode):
    api = config.setdefault("api", {"tag": "api"})
    api["listen"] = API_SOCKETS[mode]
    services = api.setdefault("services", [])
    if "HandlerService" not in services:
        services.append("HandlerService")
    for inbound in config.get("inbounds", []):
        if inbound.get("protocol") in {"vless", "trojan"} and not inbound.get("tag"):
            inbound["tag"] = f"deytt-{inbound['protocol']}-{inbound['port']}"
    return config


def _split_accounts(config):
    """Only managed VLESS/Trojan client lists can bypass full activation."""
    structure = deepcopy(config)
    accounts = {}
    for inbound in structure.get("inbounds", []):
        settings = inbound.get("settings", {})
        protocol, tag = inbound.get("protocol"), inbound.get("tag")
        if protocol not in {"vless", "trojan"} or "clients" not in settings:
            continue
        if not tag or tag in accounts:
            raise GuardError("invalid_account_inbound")
        users = {}
        expected = {"email", "level", "id", "flow"} if protocol == "vless" else {"email", "level", "password"}
        for user in settings.pop("clients"):
            email = user.get("email", "").lower()
            if not email or email in users or not user.keys() <= expected:
                raise GuardError("unsupported_account")
            users[email] = user
        accounts[tag] = (protocol, users)
    return structure, accounts


def _account_signature(protocol, user):
    fields = ("id", "flow") if protocol == "vless" else ("password",)
    return (user.get("level", 0), *(user.get(field, "") for field in fields))


def _live_accounts(runtime, tag, protocol):
    raw = json.loads(runtime.api("inbounduser", f"-tag={tag}"))
    return {
        user["email"].lower(): _account_signature(protocol, {**user["account"], "level": user.get("level", 0)})
        for user in raw.get("users", [])
    }


def _reconcile_accounts(runtime, inbounds):
    additions, changed = [], {}
    for tag, (protocol, users) in inbounds.items():
        current = _live_accounts(runtime, tag, protocol)
        wanted = {email: _account_signature(protocol, user) for email, user in users.items()}
        if current == wanted:
            continue
        changed[tag] = (protocol, wanted)
        removed = [email for email, signature in current.items() if wanted.get(email) != signature]
        if removed:
            output = runtime.api("rmu", f"-tag={tag}", *removed)
            if f"Removed {len(removed)} user(s) in total." not in output.splitlines():
                raise GuardError("account_remove_failed")
        added = [user for email, user in users.items() if current.get(email) != wanted[email]]
        if added:
            settings = {"clients": added}
            if protocol == "vless":
                settings["decryption"] = "none"
            additions.append({"tag": tag, "protocol": protocol, "port": 1, "settings": settings})
    if additions:
        runtime.api("adu", "stdin:", payload=json.dumps({"inbounds": additions}))
    for tag, (protocol, wanted) in changed.items():
        if _live_accounts(runtime, tag, protocol) != wanted:
            raise GuardError("account_verification_failed")


def _wait_stable(runtime):
    deadline = time.monotonic() + STABILITY_TIMEOUT_SECONDS
    active_since = None
    while time.monotonic() < deadline:
        now = time.monotonic()
        if runtime.is_active():
            if active_since is None:
                active_since = now
            if now - active_since >= STABILITY_WINDOW_SECONDS:
                return
        else:
            active_since = None
        time.sleep(POLL_INTERVAL_SECONDS)
    raise GuardError("service_unstable")


@contextmanager
def _config_lock(directory):
    import fcntl

    descriptor = os.open(
        directory / ".xray-config.lock",
        os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600,
    )
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid():
            raise GuardError("unsafe_lock_file")
        os.fchmod(descriptor, 0o600)
        deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise GuardError("lock_timeout") from None
                time.sleep(POLL_INTERVAL_SECONDS)
        yield
    finally:
        os.close(descriptor)


def _read_regular(path):
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_CONFIG_BYTES:
            raise GuardError("invalid_config_file")
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            content = handle.read(MAX_CONFIG_BYTES + 1)
        if len(content) > MAX_CONFIG_BYTES:
            raise GuardError("invalid_config_file")
        return content, metadata
    finally:
        os.close(descriptor)


def _set_metadata(path, uid, gid, mode):
    os.chown(path, uid, gid)
    os.chmod(path, mode)


def _stage(directory, content, *, prefix, uid=0, gid=0, mode=0o600):
    descriptor, filename = tempfile.mkstemp(prefix=prefix, suffix=".json", dir=directory)
    path = Path(filename)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        _set_metadata(path, uid, gid, mode)
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _fsync_directory(directory):
    descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _backup_metadata(backup, metadata):
    path = backup.with_suffix(".meta")
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(descriptor, "w") as handle:
            json.dump({
                "uid": metadata.st_uid, "gid": metadata.st_gid,
                "mode": stat.S_IMODE(metadata.st_mode),
            }, handle)
            handle.flush()
            os.fsync(handle.fileno())
        _set_metadata(path, 0, 0, 0o600)
        return path
    except BaseException:
        _discard(path)
        raise


def _discard(path):
    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def _prune_backups(directory, keep):
    # Only guard-owned filename families are removed, under the writer lock.
    for path in directory.glob(".xray-backup-*"):
        if path not in keep and path.suffix in {".json", ".meta"}:
            path.unlink(missing_ok=True)


def activate_config(candidate, live, mode, *, runtime=None, enable_hot=False):
    """Return fixed codes only; failed rollback retains the recovery backup."""
    candidate, live = Path(candidate), Path(live)
    stage = backup = backup_metadata = recovery = None
    installed = False
    preserve_backup = False
    error = "preparation_failed"
    try:
        runtime = runtime or Runtime(mode)
        with _config_lock(live.parent):
            content, _ = _read_regular(candidate)
            try:
                desired = json.loads(content)
                if not isinstance(desired, dict):
                    raise ValueError
            except (ValueError, UnicodeError):
                raise GuardError("malformed_candidate") from None
            previous, metadata = _read_regular(live)
            current = json.loads(previous)
            api = current.get("api", {})
            hot = api.get("listen") == API_SOCKETS[mode] and "HandlerService" in api.get("services", [])
            if hot or enable_hot:
                normalized = with_account_api(deepcopy(desired), mode)
                if normalized != desired:
                    desired = normalized
                    content = json.dumps(desired, indent=2, ensure_ascii=False).encode()
            elif desired.get("api", {}).get("listen") in API_SOCKETS.values():
                # Full-copy replicas receive the primary config, but the management endpoint is node-local.
                if api:
                    desired["api"] = api
                else:
                    desired.pop("api")
                content = json.dumps(desired, indent=2, ensure_ascii=False).encode()
            if hot or enable_hot:
                new_structure, new_accounts = _split_accounts(desired)
            if hot:
                old_structure, old_accounts = _split_accounts(current)
                hot = old_structure == new_structure
            if mode == "lte" and not hot:
                # Restarting LTE rebuilds its managed runtime directory in ExecStartPre.
                raise GuardError("lte_requires_bootstrap")
            gid = runtime.config_gid()
            if hot and desired == current:
                _set_metadata(live, 0, gid, 0o640)
                _reconcile_accounts(runtime, new_accounts)
                return _result(True)
            stage = _stage(live.parent, content, prefix=".xray-guard-", gid=gid, mode=0o640)
            error = "validation_failed"
            runtime.validate(stage)
            if content == previous:
                _set_metadata(live, 0, gid, 0o640)
                return _result(True)
            # Recovery copies stay root-only until restored to their exact old metadata.
            error = "backup_failed"
            backup = _stage(live.parent, previous, prefix=".xray-backup-")
            backup_metadata = _backup_metadata(backup, metadata)
            _fsync_directory(live.parent)
            error = "activation_failed"
            staged_metadata = stage.stat()
            try:
                os.replace(stage, live)
                stage = None
                installed = True
                _fsync_directory(live.parent)
                if hot:
                    _reconcile_accounts(runtime, new_accounts)
                else:
                    runtime.restart()
                    _wait_stable(runtime)
                    if enable_hot:
                        _reconcile_accounts(runtime, new_accounts)
                preserve_backup = True
                _prune_backups(live.parent, {backup, backup_metadata})
                return _result(True, True)
            except Exception:
                if not installed:
                    # A signal can be raised after rename completed but before
                    # Python records it. The inode proves whether live moved.
                    try:
                        current_metadata = live.stat()
                    except OSError:
                        preserve_backup = True
                        return _result(False, False, "activation_failed", "failed")
                    installed = (
                        current_metadata.st_dev, current_metadata.st_ino
                    ) == (staged_metadata.st_dev, staged_metadata.st_ino)
                    if installed:
                        stage = None
                if not installed:
                    raise
                try:
                    recovery = _stage(
                        live.parent, previous, prefix=".xray-restore-",
                        uid=metadata.st_uid, gid=metadata.st_gid,
                        mode=stat.S_IMODE(metadata.st_mode),
                    )
                    os.replace(recovery, live)
                    recovery = None
                    _fsync_directory(live.parent)
                    if hot:
                        _reconcile_accounts(runtime, old_accounts)
                    else:
                        runtime.restart()
                        _wait_stable(runtime)
                    return _result(False, True, "activation_failed", "succeeded")
                except Exception:
                    preserve_backup = True
                    return _result(False, True, "activation_failed", "failed")
    except GuardError as exc:
        return _result(False, installed, str(exc))
    except Exception:
        return _result(False, installed, error)
    finally:
        _discard(stage)
        _discard(recovery)
        # Successful activation keeps one previous config pair; failed recovery
        # also preserves its original root-only evidence.
        if not preserve_backup:
            _discard(backup)
            _discard(backup_metadata)


class _JsonParser(argparse.ArgumentParser):
    def error(self, message):
        raise GuardError("invalid_arguments")


def _install_signal_handlers():
    guarded = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP", "SIGINT") if hasattr(signal, name)]
    previous = [(number, signal.getsignal(number)) for number in guarded]

    def interrupt(number, frame):
        # A second termination signal must not interrupt restoration halfway.
        for value in guarded:
            signal.signal(value, signal.SIG_IGN)
        raise GuardError("interrupted")

    for number in guarded:
        signal.signal(number, interrupt)
    return previous


def main(argv=None):
    signal_handlers = []
    try:
        parser = _JsonParser(add_help=False)
        parser.add_argument("--candidate", required=True)
        parser.add_argument("--live", required=True)
        parser.add_argument("--mode", required=True, choices=API_SOCKETS)
        parser.add_argument("--enable-hot", action="store_true")
        args = parser.parse_args(argv)
        if not hasattr(os, "geteuid") or os.geteuid() != 0:
            result = _result(False, error="root_required")
        else:
            signal_handlers = _install_signal_handlers()
            result = activate_config(args.candidate, args.live, args.mode, enable_hot=args.enable_hot)
    except Exception:
        result = _result(False, error="invalid_arguments")
    finally:
        for number, handler in signal_handlers:
            signal.signal(number, handler)
    print(json.dumps(result, separators=(",", ":")))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
