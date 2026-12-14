"""Authenticated encryption for platform fields using deployment-managed keys."""

import base64
import os
import secrets
import sqlite3
from pathlib import Path

from dotenv import dotenv_values, set_key

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ENCRYPTION_KEY_ENV = "CAMPUSCARE_FIELD_ENCRYPTION_KEY"


def _database_has_encrypted_fields(database_path: Path) -> bool:
    """Check known encrypted columns without opening a writable database connection."""
    if not database_path.exists():
        return False
    fields = (
        ("users", "email"),
        ("users", "student_id"),
        ("users", "department"),
        ("users", "name"),
        ("responders", "phone"),
        ("incidents", "location"),
        ("incidents", "follow_up"),
        ("incidents", "closure_details"),
        ("incident_updates", "note"),
        ("student_reports", "description"),
        ("student_reports", "summary"),
        ("student_reports", "guidance_json"),
        ("student_reports", "follow_up_response"),
        ("student_follow_ups", "response"),
    )
    uri = database_path.resolve().as_uri() + "?mode=ro"
    try:
        db = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise RuntimeError(
            "Cannot inspect the existing database safely; encryption key was not changed."
        ) from exc
    try:
        tables = {
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        for table, column in fields:
            if table not in tables:
                continue
            columns = {
                row[1] for row in db.execute(f'PRAGMA table_info("{table}")')
            }
            if column not in columns:
                continue
            found = db.execute(
                f'SELECT 1 FROM "{table}" WHERE "{column}" LIKE ? LIMIT 1',
                ("enc1:%",),
            ).fetchone()
            if found:
                return True
        return False
    except sqlite3.Error as exc:
        raise RuntimeError(
            "Cannot inspect the existing database safely; encryption key was not changed."
        ) from exc
    finally:
        db.close()


def ensure_field_encryption_key(database_path: Path, env_path: Path) -> bool:
    """Initialize a local key only when no existing encrypted value needs it."""
    active_key = os.getenv(ENCRYPTION_KEY_ENV, "").strip()
    if not active_key and env_path.is_file():
        file_key = dotenv_values(env_path).get(ENCRYPTION_KEY_ENV)
        active_key = file_key.strip() if isinstance(file_key, str) else ""
        if active_key:
            os.environ[ENCRYPTION_KEY_ENV] = active_key
    if active_key:
        return False

    if _database_has_encrypted_fields(database_path):
        raise RuntimeError(
            f"{ENCRYPTION_KEY_ENV} is missing, but the database contains encrypted "
            "data. Restore the matching key; no replacement key was generated."
        )

    key = FieldCipher.generate_key()
    env_path.parent.mkdir(parents=True, exist_ok=True)
    result = set_key(
        str(env_path), ENCRYPTION_KEY_ENV, key, quote_mode="never"
    )
    written = result[0]
    if not written:
        raise RuntimeError(
            f"Could not persist {ENCRYPTION_KEY_ENV}; the database was not opened."
        )
    os.environ[ENCRYPTION_KEY_ENV] = key
    return True


class FieldCipher:
    """Encrypt database fields with AES-256-GCM and environment-managed keys."""

    def __init__(
        self, active_key: str | None = None, previous_keys: str | None = None,
    ) -> None:
        """Load the active encryption key and optional comma-separated old keys."""
        active = active_key or os.getenv(ENCRYPTION_KEY_ENV, "")
        previous = previous_keys or os.getenv("CAMPUSCARE_FIELD_DECRYPTION_KEYS", "")
        if not active:
            raise RuntimeError(
                f"{ENCRYPTION_KEY_ENV} is required to open the platform database."
            )
        self._active_key = self._decode_key(active)
        self._keys = [self._active_key]
        self._keys.extend(
            self._decode_key(value.strip())
            for value in previous.split(",")
            if value.strip()
        )

    @staticmethod
    def _decode_key(value: str) -> bytes:
        """Decode a URL-safe base64 key and enforce AES-256 length."""
        try:
            key = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        except (ValueError, TypeError) as exc:
            raise RuntimeError("Encryption keys must be URL-safe base64.") from exc
        if len(key) != 32:
            raise RuntimeError(f"{ENCRYPTION_KEY_ENV} must decode to 32 bytes.")
        return key

    @staticmethod
    def generate_key() -> str:
        """Create a URL-safe random AES-256 key for operator setup."""
        return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")

    def encrypt(self, value: str | None, *, context: str) -> str | None:
        """Encrypt a value with a fresh nonce and authenticated field context."""
        if value is None:
            return None
        nonce = secrets.token_bytes(12)
        encrypted = AESGCM(self._active_key).encrypt(
            nonce, value.encode("utf-8"), context.encode("utf-8")
        )
        token = base64.urlsafe_b64encode(nonce + encrypted).decode("ascii")
        return "enc1:" + token

    def decrypt(self, value: str | None, *, context: str) -> str | None:
        """Authenticate and decrypt a field with its table/column context."""
        if value is None or value == "":
            return value
        if not value.startswith("enc1:"):
            raise ValueError(f"Unencrypted platform field detected: {context}.")
        try:
            raw = base64.urlsafe_b64decode(value[5:].encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise ValueError(f"Invalid encrypted platform field: {context}.") from exc
        if len(raw) < 28:
            raise ValueError(f"Invalid encrypted platform field: {context}.")
        nonce, ciphertext = raw[:12], raw[12:]
        for key in self._keys:
            try:
                plain = AESGCM(key).decrypt(nonce, ciphertext, context.encode("utf-8"))
            except InvalidTag:
                continue
            try:
                return plain.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError(f"Invalid encrypted platform field: {context}.") from exc
        raise ValueError(f"Could not authenticate encrypted platform field: {context}.")

    def lookup_digest(self, value: str, *, context: str) -> str:
        """Create an HMAC index for exact lookups without plaintext storage."""
        import hashlib
        import hmac

        derived_key = hmac.new(
            self._active_key, f"campuscare-index:{context}".encode("utf-8"),
            hashlib.sha256,
        ).digest()
        return hmac.new(
            derived_key, value.strip().casefold().encode("utf-8"), hashlib.sha256
        ).hexdigest()

    def uses_active_key(self, value: str, *, context: str) -> bool:
        """Return whether an authenticated ciphertext uses the active key."""
        if not value.startswith("enc1:"):
            return False
        raw = base64.urlsafe_b64decode(value[5:].encode("ascii"))
        if len(raw) < 28:
            return False
        nonce, ciphertext = raw[:12], raw[12:]
        try:
            AESGCM(self._active_key).decrypt(nonce, ciphertext, context.encode("utf-8"))
            return True
        except InvalidTag:
            return False

