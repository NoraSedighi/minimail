"""Registration and login logic."""
import hashlib
import hmac
import re
import secrets

from mailserver.storage import Storage

PBKDF2_ITERATIONS = 200_000
SALT_SIZE = 16
HASH_NAME = "sha256"
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class AuthService:
    def __init__(self, storage: Storage):
        self.storage = storage

    @staticmethod
    def valid_username(username):
        return isinstance(username, str) and USERNAME_PATTERN.fullmatch(username) is not None

    @staticmethod
    def _hash_password(password, salt):
        return hashlib.pbkdf2_hmac(
            HASH_NAME, password.encode("utf-8"), salt, PBKDF2_ITERATIONS
        )

    def register(self, username, password):
        if not self.valid_username(username) or not isinstance(password, str) or not password:
            return 400

        username = username.lower()
        salt = secrets.token_bytes(SALT_SIZE)
        password_hash = self._hash_password(password, salt)

        if not self.storage.create_user(username, salt, password_hash):
            return 409
        return 200

    def login(self, username, password):
        if not self.valid_username(username) or not isinstance(password, str) or not password:
            return 400

        user = self.storage.get_user(username.lower())
        if user is None:
            return 401

        candidate = self._hash_password(password, user["salt"])
        if not hmac.compare_digest(candidate, user["password_hash"]):
            return 401
        return 200
