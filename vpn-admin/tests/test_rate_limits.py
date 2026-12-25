from collections import defaultdict

from app.routers._shared import operations


def test_rate_limit_cleanup_preserves_entries_for_their_configured_window(monkeypatch):
    now = [1_000.0]
    monkeypatch.setattr(operations.time, "time", lambda: now[0])
    monkeypatch.setattr(operations, "rate_limits", defaultdict(list))
    monkeypatch.setattr(operations, "_rate_limit_periods", {}, raising=False)

    for _ in range(100):
        assert operations.check_rate_limit(
            "tg:42001", "app_failure_event", limit=100, period=86_400
        )
    assert not operations.check_rate_limit(
        "tg:42001", "app_failure_event", limit=100, period=86_400
    )

    now[0] += 601
    for i in range(101):
        assert operations.check_rate_limit(f"ip:{i}", "short", limit=1, period=60)

    assert not operations.check_rate_limit(
        "tg:42001", "app_failure_event", limit=100, period=86_400
    )

    now[0] += 86_400
    assert operations.check_rate_limit("cleanup", "short", limit=1, period=60)
    assert operations.check_rate_limit(
        "tg:42001", "app_failure_event", limit=100, period=86_400
    )
