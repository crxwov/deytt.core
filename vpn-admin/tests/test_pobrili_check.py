import json
import sys
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.external_probe.pobrili_check import (
    DEFAULT_DOMAINS,
    check_domain,
    check_one,
    load_domains,
)


def test_default_domains_contains_cascade_it_endpoint():
    assert "tr-it.deytt.space" in DEFAULT_DOMAINS
    assert "it.deytt.space" not in DEFAULT_DOMAINS


def test_load_domains_reads_custom_or_fallback(tmp_path):
    assert load_domains(tmp_path / "nonexistent.env") == list(DEFAULT_DOMAINS)

    env_file = tmp_path / "probe.env"
    env_file.write_text('DEYTT_CHECK_DOMAINS="foo.space, bar.space"\n', encoding="utf-8")
    assert load_domains(env_file) == ["foo.space", "bar.space"]


def test_check_one_sends_user_agent_and_handles_exception():
    with patch("urllib.request.urlopen") as mock_urlopen:
        mock_urlopen.side_effect = urllib.error.URLError("connection refused")
        res = check_one("deytt.space", timeout=5)
        assert res["verdict"] == "error"
        assert res["target"] == "deytt.space"
        assert "connection refused" in res["err"]

        # Check request headers sent to urllib
        call_args = mock_urlopen.call_args[0]
        req = call_args[0]
        assert req.get_header("User-agent") is not None
        assert "Chrome" in req.get_header("User-agent")


def test_check_one_parses_successful_response():
    fake_body = {
        "verdict": "clean",
        "title": "Блокировки нет",
        "ru": [{"label": "Beeline", "verdict": "clean", "tls": {"handshake": True}}],
        "world": None,
    }
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(fake_body).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_resp):
        res = check_one("deytt.space", timeout=5)
        assert res["verdict"] == "clean"
        assert res["title"] == "Блокировки нет"
        assert len(res["probes"]) == 1
        assert res["probes"][0]["short"] == "Билайн"
        assert res["probes"][0]["tls_ok"] is True
