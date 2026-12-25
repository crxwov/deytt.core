"""Failure injection for standalone, serialized Xray config activation."""

from contextlib import nullcontext
import json
import os
from pathlib import Path
import stat
import sys
import threading
from types import SimpleNamespace

import pytest

from app.scripts import xray_config_guard as guard


OLD_CONFIG = b'{"inbounds":[],"private-fixture":"old"}\n'
NEW_CONFIG = b'{"inbounds":[],"private-fixture":"new"}\n'


class FakeRuntime:
    def __init__(self):
        self.validated = []
        self.restarts = 0
        self.reject = False
        self.failed_restarts = set()
        self.unstable_restarts = set()

    def config_gid(self):
        return 1234

    def validate(self, path):
        self.validated.append((path, path.read_bytes()))
        if self.reject:
            raise guard.GuardError("validation_failed")

    def restart(self):
        self.restarts += 1
        if self.restarts in self.failed_restarts:
            raise RuntimeError("sensitive-output-must-not-escape")

    def is_active(self):
        return self.restarts not in self.unstable_restarts


@pytest.fixture
def scenario(monkeypatch, tmp_path):
    live = tmp_path / "config.json"
    candidate = tmp_path / "candidate.json"
    live.write_bytes(OLD_CONFIG)
    live.chmod(0o640)
    candidate.write_bytes(NEW_CONFIG)
    metadata_calls = []

    def set_metadata(path, uid, gid, mode):
        metadata_calls.append((Path(path), uid, gid, mode))
        os.chmod(path, mode)

    monkeypatch.setattr(guard, "_set_metadata", set_metadata)
    monkeypatch.setattr(guard, "_config_lock", lambda _: nullcontext())
    monkeypatch.setattr(guard, "_fsync_directory", lambda _: None)
    clock = [0.0]

    def advance(duration):
        clock[0] += duration

    monkeypatch.setattr(guard, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=advance))
    return SimpleNamespace(
        live=live, candidate=candidate, runtime=FakeRuntime(),
        directory=tmp_path, metadata_calls=metadata_calls,
    )


def activate(scenario):
    return guard.activate_config(
        scenario.candidate, scenario.live, "host", runtime=scenario.runtime,
    )


def test_success_validates_exact_restricted_staged_bytes_and_restarts(scenario):
    result = activate(scenario)

    assert result == {"ok": True, "changed": True, "error": "", "rollback": "not_needed"}
    assert scenario.live.read_bytes() == NEW_CONFIG
    staged, contents = scenario.runtime.validated[0]
    assert staged.parent == scenario.live.parent
    assert contents == NEW_CONFIG
    assert scenario.metadata_calls[0] == (staged, 0, 1234, 0o640)
    assert scenario.runtime.restarts == 1
    backups = list(scenario.directory.glob(".xray-backup-*.json"))
    assert len(backups) == 1 and backups[0].read_bytes() == OLD_CONFIG
    assert backups[0].with_suffix(".meta").exists()
    assert not list(scenario.directory.glob(".xray-guard-*.json"))


def test_success_keeps_only_one_previous_config_pair(scenario):
    assert activate(scenario)["ok"] is True
    first_backup = list(scenario.directory.glob(".xray-backup-*.json"))[0]
    scenario.candidate.write_bytes(b'{"inbounds":[],"private-fixture":"third"}\n')

    assert activate(scenario)["ok"] is True

    backups = list(scenario.directory.glob(".xray-backup-*.json"))
    sidecars = list(scenario.directory.glob(".xray-backup-*.meta"))
    assert len(backups) == len(sidecars) == 1
    assert backups[0].read_bytes() == NEW_CONFIG
    assert not first_backup.exists() and not first_backup.with_suffix(".meta").exists()


@pytest.mark.parametrize("content", [b"INVALID secret-key", b"[]", b"\xff"])
def test_malformed_candidate_cannot_replace_live_config(scenario, content):
    scenario.candidate.write_bytes(content)

    result = activate(scenario)

    assert result["error"] == "malformed_candidate"
    assert result["ok"] is False
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert not scenario.runtime.validated
    assert scenario.runtime.restarts == 0


def test_unreadable_candidate_preserves_live_config(scenario, monkeypatch):
    original = guard._read_regular

    def fail_read(path):
        if path == scenario.candidate:
            raise PermissionError("sensitive-unreadable-path")
        return original(path)

    monkeypatch.setattr(guard, "_read_regular", fail_read)
    result = activate(scenario)

    assert result["ok"] is False
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert scenario.runtime.restarts == 0
    assert "sensitive" not in json.dumps(result)


def test_child_outputs_are_suppressed_and_commands_are_bounded(monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(guard.subprocess, "run", run)
    guard._run(["fixture-validator"])
    assert calls[0]["stdout"] == guard.subprocess.DEVNULL
    assert calls[0]["stderr"] == guard.subprocess.DEVNULL
    assert calls[0]["stdin"] == guard.subprocess.DEVNULL
    assert calls[0]["timeout"] == 10


def test_backup_failure_never_replaces_live_config(scenario, monkeypatch):
    def fail_backup(*args):
        raise OSError("private metadata failure")

    monkeypatch.setattr(guard, "_backup_metadata", fail_backup)
    result = activate(scenario)
    assert result["ok"] is False and result["error"] == "backup_failed"
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert scenario.runtime.restarts == 0
    assert not list(scenario.directory.glob(".xray-*"))


def test_runtime_identity_validation_rejection_never_installs(scenario):
    scenario.runtime.reject = True
    result = activate(scenario)

    assert result["error"] == "validation_failed"
    assert scenario.runtime.validated[0][1] == NEW_CONFIG
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert scenario.runtime.restarts == 0
    assert not list(scenario.directory.glob(".xray-*.json"))


def test_failed_restart_restores_exact_old_bytes_and_metadata(scenario):
    scenario.live.chmod(0o600)
    before = scenario.live.stat()
    scenario.runtime.failed_restarts = {1}
    result = activate(scenario)

    assert result == {"ok": False, "changed": True, "error": "activation_failed", "rollback": "succeeded"}
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert scenario.runtime.restarts == 2
    restored = scenario.metadata_calls[-1]
    assert restored[1:] == (before.st_uid, before.st_gid, stat.S_IMODE(before.st_mode))
    assert not list(scenario.directory.glob(".xray-*.json"))


def test_unstable_service_rolls_back_even_after_restart_command_succeeded(scenario):
    scenario.runtime.unstable_restarts = {1}
    result = activate(scenario)

    assert result["ok"] is False
    assert result["rollback"] == "succeeded"
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert scenario.runtime.restarts == 2


def test_failed_rollback_restart_stays_failed_and_retains_private_backup(scenario):
    original_metadata = scenario.live.stat()
    scenario.runtime.failed_restarts = {1, 2}
    result = activate(scenario)

    assert result["ok"] is False
    assert result["rollback"] == "failed"
    assert scenario.live.read_bytes() == OLD_CONFIG
    backups = list(scenario.directory.glob(".xray-backup-*.json"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == OLD_CONFIG
    assert next(item for item in scenario.metadata_calls if item[0] == backups[0])[1:] == (0, 0, 0o600)
    sidecar = backups[0].with_suffix(".meta")
    assert json.loads(sidecar.read_text()) == {
        "uid": original_metadata.st_uid, "gid": original_metadata.st_gid,
        "mode": stat.S_IMODE(original_metadata.st_mode),
    }
    assert next(item for item in scenario.metadata_calls if item[0] == sidecar)[1:] == (0, 0, 0o600)


def test_failed_rollback_replace_preserves_backup_and_reports_failure(scenario, monkeypatch):
    scenario.runtime.failed_restarts = {1}
    original = guard.os.replace

    def fail_restore(source, destination):
        if Path(source).name.startswith(".xray-restore-"):
            raise OSError("sensitive filesystem failure")
        return original(source, destination)

    monkeypatch.setattr(guard.os, "replace", fail_restore)
    result = activate(scenario)

    assert result["ok"] is False
    assert result["rollback"] == "failed"
    assert scenario.live.read_bytes() == NEW_CONFIG
    backups = list(scenario.directory.glob(".xray-backup-*.json"))
    assert len(backups) == 1 and backups[0].read_bytes() == OLD_CONFIG
    assert not list(scenario.directory.glob(".xray-restore-*.json"))
    assert "sensitive" not in json.dumps(result)


def test_unchanged_content_is_validated_and_permissions_repaired_without_restart(scenario):
    scenario.candidate.write_bytes(OLD_CONFIG)
    result = activate(scenario)

    assert result["ok"] is True and result["changed"] is False
    assert len(scenario.runtime.validated) == 1
    assert scenario.runtime.restarts == 0
    assert scenario.metadata_calls[-1] == (scenario.live, 0, 1234, 0o640)
    assert not list(scenario.directory.glob(".xray-*.json"))


def _hot_configs(scenario):
    original = {"inbounds": [{"protocol": "vless", "port": 20443, "tag": "vless",
                              "settings": {"clients": [
                                  {"email": "reset@example.test", "id": "previous"},
                                  {"email": "other@example.test", "id": "unchanged"},
                              ]}}]}
    guard.with_account_api(original, "host")
    scenario.live.write_text(json.dumps(original))
    original["inbounds"][0]["settings"]["clients"][0]["id"] = "replacement"
    scenario.candidate.write_text(json.dumps(original))


@pytest.mark.parametrize("fail_add", [False, True])
def test_key_rotation_updates_only_its_account_without_restarting(scenario, fail_add):
    _hot_configs(scenario)
    original = scenario.live.read_bytes()
    accounts = {"reset@example.test": "previous", "other@example.test": "unchanged"}
    removals = []

    def api(command, *args, payload=None):
        if command == "inbounduser":
            return json.dumps({"users": [{"email": mail, "account": {"id": uuid}}
                                        for mail, uuid in accounts.items()]})
        if command == "rmu":
            for mail in args[1:]:
                removals.append(mail)
                del accounts[mail]
            return f"Removed {len(args) - 1} user(s) in total.\n"
        for inbound in json.loads(payload)["inbounds"]:
            for user in inbound["settings"]["clients"]:
                if user["id"] != "replacement" or not fail_add:
                    accounts[user["email"]] = user["id"]
        return ""

    scenario.runtime.api = api
    result = activate(scenario)

    assert scenario.runtime.restarts == 0
    assert removals == ["reset@example.test"]
    assert accounts == {"other@example.test": "unchanged",
                        "reset@example.test": "previous" if fail_add else "replacement"}
    if fail_add:
        assert result["rollback"] == "succeeded"
        assert scenario.live.read_bytes() == original
    else:
        assert result["ok"] and result["changed"]


def test_replica_never_inherits_privileged_api_before_bootstrap(scenario):
    base = {"api": {"listen": "127.0.0.1:10085", "services": ["StatsService"]}, "inbounds": []}
    scenario.live.write_text(json.dumps(base))
    candidate = guard.with_account_api(json.loads(scenario.live.read_bytes()), "host")
    scenario.candidate.write_text(json.dumps(candidate))

    assert activate(scenario)["ok"]
    assert json.loads(scenario.live.read_bytes()) == base


def test_metadata_failure_before_activation_preserves_live_config(scenario, monkeypatch):
    def fail_permissions(*args):
        raise PermissionError("sensitive group or path")

    monkeypatch.setattr(guard, "_set_metadata", fail_permissions)
    result = activate(scenario)

    assert result["ok"] is False
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert scenario.runtime.restarts == 0
    assert not list(scenario.directory.glob(".xray-*.json"))


def test_interrupted_activation_restores_old_config_under_lock(scenario, monkeypatch):
    original_restart = scenario.runtime.restart

    def interrupted_once():
        original_restart()
        if scenario.runtime.restarts == 1:
            raise guard.GuardError("interrupted")

    monkeypatch.setattr(scenario.runtime, "restart", interrupted_once)
    result = activate(scenario)
    assert result["ok"] is False and result["rollback"] == "succeeded"
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert scenario.runtime.restarts == 2


def test_signal_after_real_rename_before_state_update_still_rolls_back(scenario, monkeypatch):
    original_replace = guard.os.replace

    def interrupt_after_rename(source, destination):
        original_replace(source, destination)
        if Path(source).name.startswith(".xray-guard-"):
            raise guard.GuardError("interrupted")

    monkeypatch.setattr(guard.os, "replace", interrupt_after_rename)
    result = activate(scenario)

    assert result["ok"] is False and result["rollback"] == "succeeded"
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert scenario.runtime.restarts == 1


def test_failed_rename_before_any_write_does_not_restart_or_rollback(scenario, monkeypatch):
    def fail_rename(*args):
        raise PermissionError("rename rejected before mutation")

    monkeypatch.setattr(guard.os, "replace", fail_rename)
    result = activate(scenario)

    assert result["ok"] is False and result["rollback"] == "not_needed"
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert scenario.runtime.restarts == 0
    assert not list(scenario.directory.glob(".xray-*"))


def test_signal_handler_ignores_repeated_termination_before_raising(monkeypatch):
    assignments = {}
    fake_signal = SimpleNamespace(
        SIGTERM=15, SIGHUP=1, SIGINT=2, SIG_IGN="ignore",
        getsignal=lambda number: "old-handler",
        signal=lambda number, handler: assignments.__setitem__(number, handler),
    )
    monkeypatch.setattr(guard, "signal", fake_signal)
    previous = guard._install_signal_handlers()
    assert previous == [(15, "old-handler"), (1, "old-handler"), (2, "old-handler")]
    with pytest.raises(guard.GuardError, match="interrupted"):
        assignments[15](15, None)
    assert assignments == {15: "ignore", 1: "ignore", 2: "ignore"}


def test_host_validation_uses_effective_service_user_and_all_groups(monkeypatch, tmp_path):
    calls = []
    fake_pwd = SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=42, pw_gid=43, pw_name="xray-user"))
    fake_grp = SimpleNamespace(getgrnam=lambda name: SimpleNamespace(gr_gid={"primary": 44, "hysteria": 45, "xray-config": 46}[name]))
    monkeypatch.setitem(sys.modules, "pwd", fake_pwd)
    monkeypatch.setitem(sys.modules, "grp", fake_grp)
    monkeypatch.setattr(guard.os, "getgrouplist", lambda *_: [44, 47], raising=False)

    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="User=xray-user\nGroup=primary\nSupplementaryGroups=hysteria xray-config\nDynamicUser=no\n")

    monkeypatch.setattr(guard, "_run", run)
    staged = tmp_path / "candidate.json"
    guard.Runtime("host").validate(staged)

    assert calls[1] == [
        "setpriv", "--reuid=42", "--regid=44", "--groups=44,45,46,47",
        "--no-new-privs", "--", "/usr/local/bin/xray", "run", "-test", "-config", str(staged),
    ]


def test_docker_uses_mount_directory_gid_and_image_user(monkeypatch, tmp_path):
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout="xray\n")

    monkeypatch.setattr(guard, "_run", run)
    runtime = guard.Runtime("docker")
    assert runtime.config_gid() == 65532
    runtime.validate(tmp_path / ".xray-guard-fixture.json")
    runtime.restart()
    assert runtime.is_active() is True
    assert calls[0][0] == [
        "docker", "compose", "--env-file", ".env", "-f", "docker-compose.yml",
        "run", "--rm", "--no-deps", "xray", "run", "-test", "-config", "/etc/xray/.xray-guard-fixture.json",
    ]
    assert all(kwargs["cwd"] == Path("/opt/deytt-edge") for _, kwargs in calls)
    assert all("--user" not in args for args, _ in calls)


def test_stability_check_resets_window_after_an_inactive_poll(monkeypatch):
    clock = [0.0]
    observations = iter([True, True, False, True, True, True, True])
    runtime = SimpleNamespace(is_active=lambda: next(observations))
    monkeypatch.setattr(guard, "STABILITY_WINDOW_SECONDS", 0.75)
    monkeypatch.setattr(guard, "time", SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
    ))
    guard._wait_stable(runtime)
    assert clock[0] == 1.5


def test_cli_errors_are_one_sanitized_json_and_nonzero(capsys):
    code = guard.main(["--candidate", "/private/secret-config"])
    captured = capsys.readouterr()
    assert code != 0
    assert json.loads(captured.out)["error"] == "invalid_arguments"
    assert "private" not in captured.out and captured.err == ""


def test_cli_root_requirement_does_not_expose_paths(monkeypatch, capsys):
    monkeypatch.setattr(guard.os, "geteuid", lambda: 1000, raising=False)
    code = guard.main(["--candidate", "/private/a", "--live", "/private/b", "--mode", "host"])
    captured = capsys.readouterr()
    assert code != 0
    assert json.loads(captured.out)["error"] == "root_required"
    assert "private" not in captured.out and captured.err == ""


@pytest.mark.skipif(sys.platform == "win32", reason="Uses real POSIX flock")
def test_real_flock_serializes_concurrent_writers(tmp_path):
    first_entered = threading.Event()
    release_first = threading.Event()
    second_entered = threading.Event()
    failures = []

    def first():
        try:
            with guard._config_lock(tmp_path):
                first_entered.set()
                assert release_first.wait(3)
        except Exception as exc:
            failures.append(type(exc).__name__)

    def second():
        try:
            with guard._config_lock(tmp_path):
                second_entered.set()
        except Exception as exc:
            failures.append(type(exc).__name__)

    worker1 = threading.Thread(target=first)
    worker2 = threading.Thread(target=second)
    worker1.start()
    assert first_entered.wait(2)
    worker2.start()
    assert not second_entered.wait(0.1)
    release_first.set()
    worker1.join(3)
    worker2.join(3)
    assert second_entered.is_set() and not failures


@pytest.mark.skipif(sys.platform == "win32", reason="Uses POSIX no-follow file open")
def test_symlink_candidate_is_rejected_without_reading_target(scenario):
    scenario.candidate.unlink()
    scenario.candidate.symlink_to(scenario.live)
    result = activate(scenario)
    assert result["ok"] is False
    assert scenario.live.read_bytes() == OLD_CONFIG
    assert not scenario.runtime.validated
