"""Boundary and round-trip tests for every public utility function."""

import base64

from utils import crypto
from utils.validators import Validators


def test_crypto_helpers_round_trip_and_reject_wrong_secret():
    assert len(crypto.generate_secure_token(8)) == 16
    password = crypto.generate_password(24)
    assert len(password) == 24
    hashed, salt = crypto.hash_password(password)
    assert crypto.verify_password(password, hashed, salt)
    assert not crypto.verify_password(password + "x", hashed, salt)
    assert len(crypto.generate_auth_code(8)) == 8
    assert crypto.generate_auth_code(8).isdigit()
    assert crypto.secure_compare("same", "same")
    assert not crypto.secure_compare("same", "different")
    raw = b"\x00deytt\xff"
    assert crypto.decode_base64(crypto.encode_base64(raw)) == raw


def test_all_validators_cover_valid_invalid_and_boundary_values():
    assert Validators.validate_tg_id("1")
    assert not Validators.validate_tg_id(1)
    assert not Validators.validate_tg_id("-1")
    assert Validators.validate_username(None)
    assert Validators.validate_username("user_123")
    assert not Validators.validate_username("a")
    assert Validators.validate_key_name("my key-1")
    assert not Validators.validate_key_name("\x00")
    assert Validators.validate_ip("255.255.255.255")
    assert not Validators.validate_ip("256.1.1.1")
    assert all(Validators.validate_port(port) for port in (1, 443, 65535))
    assert not any(Validators.validate_port(port) for port in (0, 65536, "443"))
    assert Validators.sanitize_string("  a\x00b\n c  ", 5) == "ab"
    encoded = base64.b64encode(b"deytt").decode()
    assert Validators.validate_base64(encoded)
    assert not Validators.validate_base64("%%%")
    assert Validators.validate_url("https://deytt.space/path?q=1")
    assert Validators.validate_url("http://localhost:8000/")
    assert not Validators.validate_url("javascript:alert(1)")
