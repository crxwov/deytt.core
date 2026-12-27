"""Регрессионные тесты безопасной синхронизации AWG."""

import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).parents[2]))
try:
    import sync_awg  # noqa: E402
except RuntimeError as exc:
    pytest.skip(str(exc), allow_module_level=True)


def test_duplicate_active_ip_aborts_sync():
    first_key = "A" * 43 + "="
    second_key = "B" * 43 + "="

    with pytest.raises(RuntimeError, match="повторяющиеся IP: 10.8.0.2"):
        sync_awg.ensure_unique_clients([
            (first_key, "10.8.0.2"),
            (second_key, "10.8.0.2"),
        ])


def test_unique_clients_are_accepted():
    sync_awg.ensure_unique_clients([
        ("A" * 43 + "=", "10.8.0.2"),
        ("B" * 43 + "=", "10.8.1.2"),
    ])


def test_release_lock_preserves_lock_file(monkeypatch, tmp_path):
    lock_file = tmp_path / "sync_awg.lock"
    monkeypatch.setattr(sync_awg, "LOCK_FILE", str(lock_file))
    fd = sync_awg.acquire_lock()
    sync_awg.release_lock(fd)
    assert lock_file.exists()
