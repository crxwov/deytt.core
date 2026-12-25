"""GET /api/external-probe/status — read-only snapshot for the probe agent TUI."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import external_probe as probe_router


def _client(monkeypatch, *, authorized: bool) -> TestClient:
    app = FastAPI()
    probe_router.register(app)
    monkeypatch.setattr(probe_router, "token_is_valid", lambda request: authorized)
    return TestClient(app)


def _patch_snapshot(monkeypatch, *, history=None, buckets=None, strips=None, history_fails=False):
    targets = [
        {
            "id": "primary-vless",
            "label": "VLESS",
            "server": "основной",
            "protocol": "VLESS / REALITY",
            "kind": "subscription",
            "profile": "🇳🇱 nl • vless＋reality",
        }
    ]
    rows = [
        {
            "id": "primary-vless",
            "label": "VLESS",
            "server": "основной",
            "protocol": "VLESS / REALITY",
            "kind": "subscription",
            "profile": "🇳🇱 nl • vless＋reality",
            "state": "ok",
            "latency_ms": 700,
            "detail": "VLESS: туннель + HTTPS 200",
            "age_seconds": 5.0,
            "observed_at": None,
        }
    ]
    monkeypatch.setattr(probe_router, "target_catalog", lambda: targets)
    monkeypatch.setattr(probe_router, "probe_store", type("S", (), {"snapshot": staticmethod(lambda t, **kw: rows)}))
    monkeypatch.setattr(probe_router, "probe_interval_seconds", lambda: 30)
    monkeypatch.setattr(probe_router, "overall_probe_state", lambda r: "ok")

    if history_fails:
        async def failing_summary(db):
            raise RuntimeError("db down")
        monkeypatch.setattr(probe_router, "probe_history_summary", failing_summary)
    else:
        async def summary(db):
            return history or {}
        monkeypatch.setattr(probe_router, "probe_history_summary", summary)

    async def bucket_list(db):
        return buckets or []
    monkeypatch.setattr(probe_router, "probe_latency_buckets", bucket_list)

    async def target_buckets(db):
        return {}
    monkeypatch.setattr(probe_router, "probe_target_latency_buckets", target_buckets)

    async def strip_map(db):
        return strips or {}
    monkeypatch.setattr(probe_router, "probe_target_strips", strip_map)


def test_status_requires_probe_token(monkeypatch):
    _patch_snapshot(monkeypatch)
    client = _client(monkeypatch, authorized=False)
    response = client.get("/api/external-probe/status")
    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}


def test_status_returns_rows_history_and_spark(monkeypatch):
    _patch_snapshot(
        monkeypatch,
        history={
            "primary-vless": {
                "history_samples_3h": 120,
                "history_failures_3h": 4,
                "history_warnings_3h": 1,
                "latency_p50_3h_ms": 650.0,
                "latency_p95_3h_ms": 900.0,
                "latency_jitter_3h_ms": 40.0,
            }
        },
        buckets=[{"bucket": 0, "median_ms": 700}],
        strips={"primary-vless": {0: 1, 1: 2}},
    )
    client = _client(monkeypatch, authorized=True)
    response = client.get("/api/external-probe/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == 1
    assert payload["overall"] == "ok"
    assert payload["interval_seconds"] == 30
    assert payload["history_available"] is True
    assert payload["spark"] == [{"bucket": 0, "median_ms": 700}]
    assert payload["strips"] == {"primary-vless": [[0, 1], [1, 2]]}
    assert payload["targets"][0]["profile"] == "🇳🇱 nl • vless＋reality"
    row = payload["rows"][0]
    assert row["state"] == "ok"
    assert row["latency_ms"] == 700
    assert row["samples_3h"] == 120
    assert row["failures_3h"] == 4
    assert row["latency_p50_3h_ms"] == 650.0


def test_status_survives_history_outage(monkeypatch):
    _patch_snapshot(monkeypatch, history_fails=True)
    client = _client(monkeypatch, authorized=True)
    response = client.get("/api/external-probe/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["history_available"] is False
    assert payload["spark"] == []
    assert payload["strips"] == {}
    row = payload["rows"][0]
    assert row["samples_3h"] == 0
    assert row["latency_p50_3h_ms"] is None
