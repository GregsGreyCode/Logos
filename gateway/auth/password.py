"""Argon2id password hashing."""

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

#: The one shortest password Logos takes, wherever one is chosen: first setup, an invite, changing your own,
#: an admin setting someone's, registration. The pages show the same number (tests/unit/test_password_rules.py).
MIN_PASSWORD_LENGTH = 10

_ph = PasswordHasher(
    time_cost=3,
    memory_cost=65536,  # 64 MiB
    parallelism=4,
    hash_len=32,
    salt_len=16,
)


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    try:
        _ph.verify(stored_hash, password)
        return True
    except VerifyMismatchError:
        return False


def needs_rehash(stored_hash: str) -> bool:
    return _ph.check_needs_rehash(stored_hash)
