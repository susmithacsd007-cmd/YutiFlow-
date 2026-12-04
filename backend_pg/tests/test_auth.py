import unittest

from backend_pg.core.security import AttemptLimits, Coordinator, SessionCapacityReached, Sessions
from backend_pg.services.auth import Account, CoordinatorAuth, InvalidCredentials, LoginRateLimited
from stage07_auth import password_hash


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = "synthetic-coordinator-password"
        cls.hash = password_hash(cls.password)

    def setUp(self):
        self.now = 100
        self.actor = Coordinator(7, 14, "Synthetic coordinator")
        self.account = Account(self.actor, self.hash, "coordinator", True)
        self.sessions = Sessions(clock=lambda: self.now, lifetime=60)
        self.auth = CoordinatorAuth(lambda email: self.account if email == "demo@example.invalid" else None,
                                    self.sessions, AttemptLimits(clock=lambda: self.now))

    def test_login_scope_and_logout(self):
        token = self.auth.login(" Demo@EXAMPLE.invalid ", self.password, address="127.0.0.1")
        self.assertEqual(self.auth.current_user(token), self.actor)
        self.assertEqual(self.auth.current_user(token).shg_id, 14)
        self.assertIsNone(self.auth.current_user("unknown"))
        self.auth.logout(token)
        self.assertIsNone(self.auth.current_user(token))

    def test_bad_credentials_role_and_inactive(self):
        cases = [
            ("missing@example.invalid", self.password, self.account),
            ("demo@example.invalid", "wrong", self.account),
            ("demo@example.invalid", self.password, Account(self.actor, self.hash, "viewer", True)),
            ("demo@example.invalid", self.password, Account(self.actor, self.hash, "coordinator", False)),
            ("demo@example.invalid", self.password, Account(self.actor, "disabled-fixture", "coordinator", True)),
        ]
        for email, password, self.account in cases:
            with self.subTest(email=email), self.assertRaises(InvalidCredentials):
                self.auth.login(email, password, address="127.0.0.1")

    def test_session_expiry_and_capacity(self):
        limited = Sessions(clock=lambda: self.now, lifetime=60, capacity=1)
        token = limited.issue(self.actor)
        with self.assertRaises(SessionCapacityReached):
            limited.issue(self.actor)
        self.now += 60
        self.assertIsNone(limited.get(token))
        self.assertIsNotNone(limited.get(limited.issue(self.actor)))

    def test_rate_limit_cannot_be_bypassed_by_changing_address(self):
        auth = CoordinatorAuth(lambda _email: self.account, self.sessions,
                               AttemptLimits(per_account=1, clock=lambda: self.now, window=30))
        with self.assertRaises(InvalidCredentials):
            auth.login("test@example.invalid", "wrong", address="127.0.0.1")
        with self.assertRaises(LoginRateLimited):
            auth.login("TEST@example.invalid", self.password, address="127.0.0.2")
        self.now += 30
        self.assertIsNotNone(auth.login("TEST@example.invalid", self.password, address="127.0.0.2"))

    def test_address_limit_spans_accounts(self):
        limit = AttemptLimits(per_address=1, capacity=2, clock=lambda: self.now)
        self.assertTrue(limit.allow("127.0.0.1", "first@example.invalid"))
        self.assertFalse(limit.allow("127.0.0.1", "second@example.invalid"))
        self.assertFalse(limit.allow("127.0.0.2", "third@example.invalid"))


if __name__ == "__main__":
    unittest.main()
