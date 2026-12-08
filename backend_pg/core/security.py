"""Short-lived, single-worker sessions for the synthetic coordinator demo."""
from dataclasses import dataclass
from hashlib import sha256
import secrets
from threading import Lock
from time import monotonic


class SessionCapacityReached(Exception):
    pass


@dataclass(frozen=True)
class Coordinator:
    user_id: int
    shg_id: int
    name: str
    role: str = "coordinator"


class Sessions:
    def __init__(self, *, lifetime=3600, capacity=2048, clock=monotonic):
        self._lifetime = lifetime
        self._capacity = capacity
        self._clock = clock
        self._lock = Lock()
        self._active = {}

    def issue(self, actor: Coordinator) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock()
            self._active = {key: session for key, session in self._active.items() if session[1] > now}
            if len(self._active) >= self._capacity:
                raise SessionCapacityReached
            self._active[self._key(token)] = (actor, now + self._lifetime)
        return token

    def get(self, token: str) -> Coordinator | None:
        key = self._key(token)
        with self._lock:
            session = self._active.get(key)
            if session is None:
                return None
            actor, expires = session
            if expires <= self._clock():
                del self._active[key]
                return None
            return actor

    def revoke(self, token: str) -> None:
        with self._lock:
            self._active.pop(self._key(token), None)

    @staticmethod
    def _key(token: str) -> bytes:
        return sha256(token.encode()).digest()


class AttemptLimits:
    """Count attempts per server-observed address and normalized email."""

    def __init__(self, *, per_address=30, per_account=5, window=300, capacity=4096, clock=monotonic):
        self._per_address = per_address
        self._per_account = per_account
        self._window = window
        self._capacity = capacity
        self._clock = clock
        self._lock = Lock()
        self._buckets = {}

    def allow(self, address: str, email: str) -> bool:
        scopes = [(("address", address), self._per_address), (("account", email), self._per_account)]
        with self._lock:
            now = self._clock()
            self._buckets = {key: bucket for key, bucket in self._buckets.items() if bucket[1] > now}
            updated = {}
            for key, limit in scopes:
                count, expires = self._buckets.get(key, (0, now + self._window))
                if count >= limit:
                    return False
                updated[key] = (count + 1, expires)
            new_entries = sum(key not in self._buckets for key in updated)
            if len(self._buckets) + new_entries > self._capacity:
                return False
            self._buckets.update(updated)
            return True
