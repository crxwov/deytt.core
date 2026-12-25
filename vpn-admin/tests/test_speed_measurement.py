from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import speed_measurement


def test_identify_edge_ip_uses_runtime_resolved_addresses(monkeypatch):
    def resolve(hostname):
        return frozenset({"203.0.113.9"}) if hostname == "de.deytt.space" else frozenset()

    monkeypatch.setattr(speed_measurement, "_resolve_host_ips", resolve)

    assert speed_measurement.identify_edge_ip("203.0.113.9") == ("de", "франкфурт")
    assert speed_measurement.identify_edge_ip("198.51.100.4") is None
    assert speed_measurement.identify_edge_ip("not-an-ip") is None


def test_download_payload_has_fixed_bounded_size():
    payload = b"".join(speed_measurement._payload())

    assert len(payload) == speed_measurement.DOWNLOAD_BYTES
    assert len(payload) == 2 * 1024 * 1024


def test_public_measurement_routes_return_no_ip_and_bound_payload(monkeypatch):
    app = FastAPI()
    app.include_router(speed_measurement.router)
    client = TestClient(app, client=("127.0.0.1", 12345))
    monkeypatch.setattr(speed_measurement, "_resolve_host_ips", lambda hostname: frozenset({"203.0.113.9"}))
    monkeypatch.setattr(speed_measurement, "_download_attempts", {})

    connection = client.get("/speed/connection", headers={"x-forwarded-for": "203.0.113.9"})
    download = client.get("/speed/measure/download", headers={"x-forwarded-for": "198.51.100.8"})
    upload = client.post("/speed/measure/upload", content=b"x" * 1024)

    assert connection.json() == {"vpn": {"code": "nl", "city": "амстердам"}}
    assert "ip" not in connection.text
    assert len(download.content) == speed_measurement.DOWNLOAD_BYTES
    assert upload.status_code == 204
