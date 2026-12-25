from _database.users import AUTH_HASH_PREFIX, _auth_token_matches, hash_auth_token


def test_auth_token_is_stored_as_digest_and_matches_case_insensitively():
    stored = hash_auth_token("AbC123")

    assert stored.startswith(AUTH_HASH_PREFIX)
    assert len(stored) == len(AUTH_HASH_PREFIX) + 64
    assert _auth_token_matches("abc123", stored)
    assert not _auth_token_matches("abc124", stored)


def test_legacy_raw_token_remains_compatible_during_migration():
    assert _auth_token_matches("AbC123", "abc123")
