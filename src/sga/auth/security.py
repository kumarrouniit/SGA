from __future__ import annotations

import hashlib
import hmac
import threading
import unicodedata
from dataclasses import dataclass
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_PASSWORD_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65_536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
)
_DUMMY_HASH: str | None = None
_DUMMY_LOCK = threading.Lock()


class PasswordHashCapacityError(RuntimeError):
    pass


@dataclass(frozen=True)
class PasswordCheck:
    valid: bool
    replacement_hash: str | None = None


def normalize_login_name(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def validate_password(password: str, minimum_length: int) -> None:
    if not minimum_length <= len(password) <= 128:
        raise ValueError(f"password must contain {minimum_length} to 128 characters")


def hash_password(
    password: str,
    minimum_length: int,
    slots: threading.BoundedSemaphore,
) -> tuple[str, dict[str, Any]]:
    validate_password(password, minimum_length)
    if not slots.acquire(blocking=False):
        raise PasswordHashCapacityError
    try:
        encoded = _PASSWORD_HASHER.hash(password)
    finally:
        slots.release()
    return encoded, _password_parameters()


def check_password(
    password_hash: str | None,
    password: str,
    slots: threading.BoundedSemaphore,
) -> PasswordCheck:
    global _DUMMY_HASH
    if not slots.acquire(blocking=False):
        raise PasswordHashCapacityError
    try:
        if _DUMMY_HASH is None:
            with _DUMMY_LOCK:
                if _DUMMY_HASH is None:
                    _DUMMY_HASH = _PASSWORD_HASHER.hash(
                        "SGA-dummy-credential-never-valid-03d5f4"
                    )
        encoded = password_hash or _DUMMY_HASH
        try:
            valid = _PASSWORD_HASHER.verify(encoded, password)
        except (VerificationError, InvalidHashError):
            valid = False
        replacement = (
            _PASSWORD_HASHER.hash(password)
            if valid and _PASSWORD_HASHER.check_needs_rehash(encoded)
            else None
        )
    finally:
        slots.release()
    return PasswordCheck(
        valid=valid and password_hash is not None, replacement_hash=replacement
    )


def password_parameters() -> dict[str, Any]:
    return _password_parameters()


def _password_parameters() -> dict[str, Any]:
    return {
        "algorithm": "argon2id",
        "version": 19,
        "time_cost": _PASSWORD_HASHER.time_cost,
        "memory_cost_kib": _PASSWORD_HASHER.memory_cost,
        "parallelism": _PASSWORD_HASHER.parallelism,
        "hash_length_bytes": _PASSWORD_HASHER.hash_len,
        "salt_length_bytes": _PASSWORD_HASHER.salt_len,
    }


def digest_token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def verify_digest(value: str, expected_digest: str) -> bool:
    return hmac.compare_digest(digest_token(value), expected_digest)
