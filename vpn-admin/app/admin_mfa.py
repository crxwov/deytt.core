"""Small TOTP and recovery-code helpers for administrator MFA."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time

from cryptography.fernet import Fernet, InvalidToken

STEP_UP_SECONDS = 300


def has_recent_step_up(session: dict, *, at: int | None = None) -> bool:
    now = time.time() if at is None else float(at)
    try:
        issued_at = float(session.get("step_up_at", 0))
        expires_at = float(session.get("step_up_until", 0))
        return issued_at <= now < expires_at <= issued_at + STEP_UP_SECONDS
    except (TypeError, ValueError):
        return False


def create_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def totp_code(secret: str, *, at: int | None = None) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    counter = int(time.time() if at is None else at) // 30
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


def verify_totp(secret: str, code: str, *, at: int | None = None) -> bool:
    return matching_totp_counter(secret, code, at=at) is not None


def matching_totp_counter(secret: str, code: str, *, at: int | None = None) -> int | None:
    candidate = str(code).strip()
    if len(candidate) != 6 or not candidate.isdigit():
        return None
    now = int(time.time() if at is None else at)
    current_counter = now // 30
    for counter in (current_counter - 1, current_counter, current_counter + 1):
        if counter >= 0 and hmac.compare_digest(
            totp_code(secret, at=counter * 30), candidate
        ):
            return counter
    return None


def _fernet(key: str) -> Fernet:
    if not key:
        raise ValueError("ADMIN_MFA_ENCRYPTION_KEY is required")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise ValueError("ADMIN_MFA_ENCRYPTION_KEY must be a valid Fernet key") from exc


def encrypt_mfa_secret(secret: str, key: str) -> str:
    return _fernet(key).encrypt(secret.encode("ascii")).decode("ascii")


def decrypt_mfa_secret(ciphertext: str, key: str) -> str:
    try:
        return _fernet(key).decrypt(ciphertext.encode("ascii")).decode("ascii")
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError) as exc:
        raise ValueError("MFA secret cannot be decrypted with the configured key") from exc


def generate_recovery_codes() -> tuple[list[str], str]:
    codes = [secrets.token_hex(10).upper() for _ in range(10)]
    hashes = [hashlib.sha256(code.encode("ascii")).hexdigest() for code in codes]
    return codes, json.dumps(hashes, separators=(",", ":"))


def consume_recovery_code(stored: str, candidate: str) -> str | None:
    try:
        hashes = json.loads(stored)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(hashes, list):
        return None
    normalized = "".join(str(candidate).split()).replace("-", "").upper()
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    matched = next(
        (index for index, item in enumerate(hashes)
         if isinstance(item, str) and hmac.compare_digest(item, digest)),
        None,
    )
    if matched is None:
        return None
    return json.dumps(
        hashes[:matched] + hashes[matched + 1 :], separators=(",", ":")
    )
