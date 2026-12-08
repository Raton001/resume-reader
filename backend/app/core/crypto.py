"""Symmetric encryption for secrets stored in the database (SMTP passwords).

The key is derived from SECRET_KEY, so rotating SECRET_KEY makes stored secrets unreadable: they must be
re-entered (re-import the SMTP spreadsheet).
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


class DecryptionError(Exception):
    pass


def _fernet() -> Fernet:
    digest = hashlib.sha256(f"secret-storage:{settings.SECRET_KEY}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError) as exc:
        raise DecryptionError("Stored secret cannot be decrypted (was SECRET_KEY changed?)") from exc
