from datetime import datetime, timezone

import pytest

from app.routers.tg import profile
from app.routers.tg.session import TG_USER_FIELDS


@pytest.mark.parametrize("value,expected_date,expected_days", [
    (datetime(2026, 9, 1, 15), "2026-09-01T15:00:00Z", 24),
    ("2026-09-01T18:00:00+03:00", "2026-09-01T15:00:00Z", 24),
    ("2026-09-26T12:00:00Z", "2026-09-26T12:00:00Z", 0),
    (None, None, None),
    ("unknown", None, None),
])
def test_registration_is_actual_elapsed_days_not_connected_time(monkeypatch, value, expected_date, expected_days):
    monkeypatch.setattr(profile, "_utcnow", lambda: datetime(2026, 9, 26, 12))
    payload = profile._profile_payload({"tg_id": 1, "registered_at": value})
    assert payload["registered_at"] == expected_date
    assert payload["service_days"] == expected_days
    assert "registered_at" in TG_USER_FIELDS


def test_future_registration_does_not_create_negative_tenure(monkeypatch):
    monkeypatch.setattr(profile, "_utcnow", lambda: datetime(2026, 9, 26))
    assert profile._registration_metadata(datetime(2026, 9, 27, tzinfo=timezone.utc))[1] == 0
