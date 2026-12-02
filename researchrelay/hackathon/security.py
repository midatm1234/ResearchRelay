"""Tokens, secrets at rest, and rate limits.

* Join codes, resume codes, organizer keys and session tokens are stored only as
  keyed HMAC-SHA256 digests; the database alone does not reveal them.
* Values the console must show again (join codes, model keys, resources handed to
  participants) are Fernet-encrypted with a key kept outside the database.
* Rate limits are counted in SQLite so every process on the host shares them.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets

from cryptography.fernet import Fernet, InvalidToken

from .store import Store

CODE_ALPHABET = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'  # no 0/O or 1/I to misread


def random_code(groups: int = 3, size: int = 4) -> str:
    return '-'.join(''.join(secrets.choice(CODE_ALPHABET) for _ in range(size)) for _ in range(groups))


def normalize_code(text: str) -> str:
    return re.sub(r'[^A-Z0-9]', '', (text or '').upper())[:64]


def new_token() -> str:
    return secrets.token_urlsafe(32)


def mask(value: str) -> str:
    value = value or ''
    if len(value) <= 8:
        return '•' * len(value)
    return '•' * 8 + value[-4:]


class SecretBox:
    """Encrypts values at rest and derives the pepper for token digests.

    The key comes from RESEARCHRELAY_HACKATHON_SECRET_KEY, or a 0600 key file
    next to the database that is created once (safely across processes).
    """

    def __init__(self, key_path: Path, env_key: str | None = None):
        key = (env_key or '').strip().encode() or self._load_or_create(Path(key_path))
        try:
            self._fernet = Fernet(key)
        except (ValueError, TypeError):
            raise ValueError('RESEARCHRELAY_HACKATHON_SECRET_KEY must be a Fernet key (32 url-safe base64 bytes)') from None
        self._pepper = hashlib.sha256(b'researchrelay-hackathon-digest:' + base64.urlsafe_b64decode(key)).digest()

    @staticmethod
    def _load_or_create(path: Path) -> bytes:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return path.read_bytes().strip()
        with os.fdopen(descriptor, 'wb') as stream:
            key = Fernet.generate_key()
            stream.write(key)
        return key

    def encrypt(self, value: str) -> bytes:
        return self._fernet.encrypt(value.encode('utf-8'))

    def decrypt(self, blob: bytes | None) -> str:
        if not blob:
            return ''
        try:
            return self._fernet.decrypt(bytes(blob)).decode('utf-8')
        except InvalidToken:
            raise ValueError('A stored secret cannot be decrypted with this server key') from None

    def digest(self, token: str) -> str:
        return hmac.new(self._pepper, token.encode('utf-8'), hashlib.sha256).hexdigest()


def allow(store: Store, name: str, subject: str, limit: int, window_seconds: int, now: float) -> bool:
    """Count one hit; False once `limit` hits arrive within the current window."""
    window = int(now // window_seconds) * window_seconds  # window start, in epoch seconds
    key = f'{name}:{window_seconds}:{subject}'
    with store.tx() as conn:
        count = conn.execute(
            'INSERT INTO rate_hits(key, window, count) VALUES(?,?,1) '
            'ON CONFLICT(key, window) DO UPDATE SET count=count+1 RETURNING count', (key, window)).fetchone()[0]
    return count <= limit


def hits(store: Store, name: str, subject: str, window_seconds: int, now: float) -> int:
    """How many hits `allow` has counted in the current window, without adding one."""
    window = int(now // window_seconds) * window_seconds
    return store.scalar('SELECT count FROM rate_hits WHERE key=? AND window=?', (f'{name}:{window_seconds}:{subject}', window), 0)


def prune_rate_hits(store: Store, now: float) -> None:
    # No limit uses a window longer than a day.
    store.execute('DELETE FROM rate_hits WHERE window < ?', (int(now) - 2 * 86400,))
