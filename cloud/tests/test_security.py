from app.security import hash_password, secure_compare, token_digest, verify_password


def test_password_hash_is_salted_and_verifiable():
    first = hash_password("correct-horse-battery")
    second = hash_password("correct-horse-battery")
    assert first.startswith("$argon2id$")
    assert first != second
    assert verify_password("correct-horse-battery", first)
    assert not verify_password("wrong-password-value", first)
    assert "correct-horse-battery" not in first


def test_token_digest_and_constant_time_compare_contract():
    assert token_digest("token") == token_digest("token")
    assert token_digest("token") != token_digest("other")
    assert secure_compare("csrf-value", "csrf-value")
    assert not secure_compare("csrf-value", "different")

