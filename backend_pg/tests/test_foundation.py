import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from backend_pg.core.config import Settings, postgres_url
from backend_pg.main import create_app
from backend_pg.schemas.status import Readiness
from backend_pg.services.readiness import UnsupportedVersion


class FoundationTests(unittest.TestCase):
    def client(self):
        with patch.dict(os.environ, {"DATABASE_URL": ""}):
            return TestClient(create_app())

    def test_only_postgresql_urls(self):
        self.assertEqual(postgres_url("postgresql://test@localhost/demo").drivername, "postgresql+psycopg")
        for invalid in ("sqlite:///demo.db", "invalid", "postgresql://localhost"):
            with self.assertRaises(ValueError):
                postgres_url(invalid)

    def test_health_and_unconfigured_readiness(self):
        with self.client() as client:
            r = client.get("/health", headers={"X-Request-ID": "test-request"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.headers["X-Request-ID"], "test-request")
            r = client.get("/ready")
            self.assertEqual(r.status_code, 503)
            self.assertEqual(r.json()["detail"]["code"], "database_unconfigured")
            self.assertEqual(r.headers["X-Request-ID"], r.json()["detail"]["requestId"])

    def test_readiness_probe_outcomes(self):
        with self.client() as client:
            client.app.state.sessions = object()
            with patch("backend_pg.api.status.probe", side_effect=UnsupportedVersion):
                self.assertEqual(client.get("/ready").json()["detail"]["code"], "postgres_version_mismatch")
            fault = OperationalError(None, None, Exception("sensitive details"))
            with patch("backend_pg.api.status.probe", side_effect=fault):
                result = client.get("/ready")
                self.assertEqual(result.status_code, 503)
                self.assertNotIn("sensitive details", result.text)
            with patch("backend_pg.api.status.probe", return_value=Readiness(serverVersion="stub", hasShgRecords=True)):
                self.assertEqual(client.get("/ready").json()["engine"], "postgresql")

    def test_session_lifetime_environment_is_validated(self):
        with patch.dict(os.environ, {"YUKTIFLOW_SESSION_TTL_SECONDS": "120"}):
            self.assertEqual(Settings.load().session_ttl_seconds, 120)
        for invalid in ("0", "86401", "unexpected-value"):
            with patch.dict(os.environ, {"YUKTIFLOW_SESSION_TTL_SECONDS": invalid}):
                with self.assertRaises(ValueError) as failure:
                    Settings.load()
                self.assertNotIn("unexpected-value", str(failure.exception))

    def test_frontend_cors(self):
        with self.client() as client:
            r = client.get("/health", headers={"Origin": "http://127.0.0.1:5173"})
            self.assertEqual(r.headers["Access-Control-Allow-Origin"], "http://127.0.0.1:5173")
            r = client.get("/health", headers={"Origin": "https://example.invalid"})
            self.assertNotIn("Access-Control-Allow-Origin", r.headers)


if __name__ == "__main__":
    unittest.main()
