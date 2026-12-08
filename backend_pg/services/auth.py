"""Coordinator credential verification and session lifecycle."""
from collections.abc import Callable
from dataclasses import dataclass, field
import secrets

from backend_pg.core.security import AttemptLimits, Coordinator, Sessions
from stage07_auth import password_hash, verify_password


class InvalidCredentials(Exception):
    pass


class LoginRateLimited(Exception):
    pass


@dataclass(frozen=True)
class Account:
    actor: Coordinator
    password_hash: str = field(repr=False)
    role: str
    active: bool


class CoordinatorAuth:
    """Verify accounts from the injected restricted lookup."""

    def __init__(self, lookup: Callable[[str], Account | None], sessions: Sessions, limits: AttemptLimits):
        self._lookup = lookup
        self._sessions = sessions
        self._limits = limits
        self._dummy_hash = password_hash(secrets.token_urlsafe(32))

    def login(self, email: str, password: str, *, address: str) -> str:
        email = email.strip().lower()
        if not email or len(email) > 254 or not password or len(password) > 256:
            raise InvalidCredentials
        if not self._limits.allow(address, email):
            raise LoginRateLimited
        account = self._lookup(email)
        eligible = account is not None and account.active and account.role in {"coordinator", "viewer"} and account.role == account.actor.role
        supported = eligible and account.password_hash.startswith("stage07-pbkdf2$")
        stored = account.password_hash if supported else self._dummy_hash
        if not verify_password(password, stored) or not supported:
            raise InvalidCredentials
        return self._sessions.issue(account.actor)

    def current_user(self, token: str) -> Coordinator | None:
        return self._sessions.get(token)

    def logout(self, token: str) -> None:
        self._sessions.revoke(token)

