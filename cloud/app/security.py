"""Library-managed passwords, bounded legacy verification, session tokens and CSRF."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading

from pwdlib import PasswordHash
from pwdlib.exceptions import HashVerificationError, UnknownHashError


PASSWORD_HASH = PasswordHash.recommended()
# Missing/revoked accounts still perform the same library-managed verification
# class as current accounts. This removes the immediate no-hash failure path;
# it is not a claim that database and network timings are constant.
DUMMY_PASSWORD_HASH = PASSWORD_HASH.hash(secrets.token_urlsafe(32))
# Current Argon2 parameters use 64 MiB per operation. Bound public login work
# separately from the shared thread pool and per-IP proxy request budgets.
# This is process-local; the production entrypoint deliberately uses one worker.
MAX_CONCURRENT_LOGIN_VERIFICATIONS = 2
LOGIN_VERIFICATION_GATE = threading.BoundedSemaphore(MAX_CONCURRENT_LOGIN_VERIFICATIONS)


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise ValueError("Passwords must contain 12–256 characters")
    return PASSWORD_HASH.hash(password, salt=salt)


def _verify_legacy_scrypt(password: str, encoded: str) -> bool:
    """Read the original format only; parameters cannot be supplied by the hash."""
    try:
        algorithm, n, r, p, salt_text, digest_text = encoded.split("$")
        if (algorithm, n, r, p) != ("scrypt", "16384", "8", "1"):
            return False
        if len(salt_text) != 24 or len(digest_text) != 44:
            return False
        salt = base64.b64decode(salt_text, altchars=b"-_", validate=True)
        expected = base64.b64decode(digest_text, altchars=b"-_", validate=True)
        if (
            len(salt) != 16
            or len(expected) != 32
            or base64.urlsafe_b64encode(salt).decode("ascii") != salt_text
            or base64.urlsafe_b64encode(expected).decode("ascii") != digest_text
        ):
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, UnicodeEncodeError):
        return False


def _verification_input_valid(password: str, encoded: str) -> bool:
    return (
        isinstance(password, str)
        and len(password) <= 256
        and isinstance(encoded, str)
        and 0 < len(encoded) <= 1024
    )


def verify_password(password: str, encoded: str) -> bool:
    """Check credentials without generating a replacement hash."""
    if not _verification_input_valid(password, encoded):
        return False
    if encoded.startswith("scrypt$"):
        return _verify_legacy_scrypt(password, encoded)
    try:
        return PASSWORD_HASH.verify(password, encoded)
    except (UnknownHashError, HashVerificationError):
        return False


def verify_password_and_update(password: str, encoded: str) -> tuple[bool, str | None]:
    """Verify and offer a library-managed replacement after successful login."""
    if not _verification_input_valid(password, encoded):
        return False, None
    if encoded.startswith("scrypt$"):
        if not _verify_legacy_scrypt(password, encoded):
            return False, None
        return True, hash_password(password)
    try:
        return PASSWORD_HASH.verify_and_update(password, encoded)
    except (UnknownHashError, HashVerificationError):
        return False, None


def new_token(size: int = 32) -> str:
    return secrets.token_urlsafe(size)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def secure_compare(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))
