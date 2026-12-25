"""Проверка Telegram Mini App initData и токенов сессий кабинета."""

import hashlib
import hmac
import json
import time

import pytest

from app.telegram_webapp import (
    InvalidInitData,
    build_data_check_string,
    hash_session_token,
    new_session_token,
    verify_init_data,
)

BOT_TOKEN = "123456:TEST-token_not_real"


def _make_init_data(params: dict, bot_token: str = BOT_TOKEN) -> str:
    check_string = build_data_check_string(params)
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    signature = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    from urllib.parse import urlencode

    return urlencode({**params, "hash": signature})


def _params(**overrides) -> dict:
    user = {"id": 777001, "first_name": "Test", "username": "tester", "language_code": "ru"}
    base = {
        "auth_date": str(int(time.time())),
        "query_id": "AAHx_yZ0",
        "user": json.dumps(user, ensure_ascii=False),
    }
    base.update(overrides)
    return base


def test_valid_init_data_returns_user():
    result = verify_init_data(BOT_TOKEN, _make_init_data(_params()))
    assert result["tg_id"] == 777001
    assert result["username"] == "tester"
    assert result["auth_date"] > 0


def test_tampered_payload_is_rejected():
    signed = _make_init_data(_params())
    verify_init_data(BOT_TOKEN, signed)  # sanity
    tampered = signed.replace("777001", "777002")
    with pytest.raises(InvalidInitData):
        verify_init_data(BOT_TOKEN, tampered)


def test_wrong_bot_token_is_rejected():
    signed = _make_init_data(_params())
    with pytest.raises(InvalidInitData):
        verify_init_data("999999:OTHER", signed)


def test_old_auth_date_is_rejected():
    stale = _params(auth_date=str(int(time.time()) - 2 * 3600))
    with pytest.raises(InvalidInitData):
        verify_init_data(BOT_TOKEN, _make_init_data(stale))


def test_future_auth_date_is_rejected():
    future = _params(auth_date=str(int(time.time()) + 300))
    with pytest.raises(InvalidInitData):
        verify_init_data(BOT_TOKEN, _make_init_data(future))


def test_missing_user_is_rejected():
    params = {"auth_date": str(int(time.time())), "query_id": "x"}
    with pytest.raises(InvalidInitData):
        verify_init_data(BOT_TOKEN, _make_init_data(params))


def test_anonymous_without_query_id_still_validates():
    # Прямой запуск Mini App не содержит query_id, но подпись обязана сходиться.
    params = _params()
    del params["query_id"]
    result = verify_init_data(BOT_TOKEN, _make_init_data(params))
    assert result["tg_id"] == 777001


def test_session_tokens_are_random_and_hashed():
    a, b = new_session_token(), new_session_token()
    assert a != b and len(a) >= 32
    assert hash_session_token(a) != a
    assert hash_session_token(a) == hashlib.sha256(a.encode()).hexdigest()


def test_redact_init_data_masks_pii_and_hash():
    from app.telegram_webapp import redact_init_data
    raw = ('auth_date=1700000000&query_id=AAHxyz&user=%7B%22id%22%3A1%2C'
           '%22first_name%22%3A%22%D0%94%D0%B6%D0%BE%D0%BD%22%7D&hash=deadbeefdeadbeefdeadbeef')
    out = redact_init_data(raw)
    assert "deadbeefdeadbeefdeadbeef" not in out
    assert "deadbeef…" in out
    assert "%D0%94" not in out          # user-JSON вырезан
    assert "auth_date=1700000000" in out  # нечувствительные поля видны
    assert "len=" in out and "sha=" in out


def _signed_fields(token, fields):
    dcs = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    out = dict(fields)
    out["hash"] = hmac.new(key, dcs.encode(), hashlib.sha256).hexdigest()
    return out


def test_verify_accepts_form_encoding_space_as_plus():
    from urllib.parse import quote_plus
    token = "42:TEST-token_form"
    user = json.dumps({"id": 7, "first_name": "A B", "username": "ab"}, ensure_ascii=False)
    fields = _signed_fields(token, {"auth_date": str(int(time.time())), "query_id": "Q1", "user": user})
    raw = "&".join(f"{quote_plus(k)}={quote_plus(v)}" for k, v in sorted(fields.items()))
    data = verify_init_data(token, raw)
    assert data["tg_id"] == 7 and data["first_name"] == "A B"


def test_verify_accepts_lazy_encoding_literal_plus_and_equals():
    """Android-энкодер, не экранирующий +/= внутри значений (прод-кейс 401)."""
    from urllib.parse import quote
    token = "42:TEST-token_lazy"
    user = json.dumps({"id": 9, "first_name": "C+D", "username": "cd"}, ensure_ascii=False)
    fields = _signed_fields(token, {"auth_date": str(int(time.time())), "query_id": "QID+abc=", "user": user})
    raw = "&".join(f"{k}={quote(v, safe='+=:')}" for k, v in sorted(fields.items()))
    assert "+" in raw.split("query_id=")[1][:10]  # '+' действительно не закодирован
    data = verify_init_data(token, raw)
    assert data["tg_id"] == 9 and data["first_name"] == "C+D" and data["query_id"] == "QID+abc="


def test_verify_rejects_tampered_hash_in_both_modes():
    token = "42:TEST-token_tamper"
    user = json.dumps({"id": 11, "first_name": "X"}, ensure_ascii=False)
    fields = _signed_fields(token, {"auth_date": str(int(time.time())), "query_id": "Q", "user": user})
    fields["user"] = json.dumps({"id": 12, "first_name": "X"}, ensure_ascii=False)
    from urllib.parse import urlencode
    raw = urlencode(sorted(fields.items()))
    with pytest.raises(InvalidInitData):
        verify_init_data(token, raw)


def _raw_with(fields, quote_via):
    from urllib.parse import urlencode
    return urlencode(sorted(fields.items()), quote_via=quote_via)


def test_stripped_fields_signature_is_rejected():
    from urllib.parse import quote_plus
    token = "42:SIG-excl"
    user = json.dumps({"id": 21, "first_name": "E"}, ensure_ascii=False)
    fields = _signed_fields(token, {
        "auth_date": str(int(time.time())), "chat_instance": "123",
        "chat_type": "sender", "user": user,
    })
    payload = dict(fields)
    payload["signature"] = "sig_value_with-underscore"
    dcs = "\n".join(f"{k}={payload[k]}" for k in sorted(payload) if k not in ("hash", "signature"))
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    payload["hash"] = hmac.new(key, dcs.encode(), hashlib.sha256).hexdigest()
    with pytest.raises(InvalidInitData):
        verify_init_data(token, _raw_with(payload, quote_plus))


def test_signature_included_convention_passes():
    """Encrypted initData Android: signature входит в подписываемую строку."""
    from urllib.parse import quote_plus
    token = "42:SIG-incl"
    user = json.dumps({"id": 22, "first_name": "F", "language_code": "ru"}, ensure_ascii=False)
    payload = {
        "auth_date": str(int(time.time())), "chat_instance": "9876543210",
        "chat_type": "sender", "user": user, "signature": "abc_DEF-123",
    }
    dcs = "\n".join(f"{k}={payload[k]}" for k in sorted(payload) if k != "hash")
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    payload["hash"] = hmac.new(key, dcs.encode(), hashlib.sha256).hexdigest()
    data = verify_init_data(token, _raw_with(payload, quote_plus))
    assert data["tg_id"] == 22


def test_wrong_token_still_rejected_for_signature_included():
    token = "42:SIG-incl"
    user = json.dumps({"id": 22, "first_name": "F"}, ensure_ascii=False)
    payload = {"auth_date": str(int(time.time())), "user": user, "signature": "s"}
    dcs = "\n".join(f"{k}={payload[k]}" for k in sorted(payload) if k != "hash")
    key = hmac.new(b"WebAppData", b"99:OTHER", hashlib.sha256).digest()
    payload["hash"] = hmac.new(key, dcs.encode(), hashlib.sha256).hexdigest()
    from urllib.parse import quote_plus
    with pytest.raises(InvalidInitData):
        verify_init_data(token, _raw_with(payload, quote_plus))
