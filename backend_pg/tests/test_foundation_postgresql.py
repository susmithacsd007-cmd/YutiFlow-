"""Exercise the actual app and its connection pool on disposable PostgreSQL."""

import os
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from backend_pg.core.security import Sessions
from backend_pg.main import create_app
from stage07_auth import password_hash


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST") == "1" and os.getenv("YUKTI_RUNTIME_TEST_URL"),
            "Requires isolated PostgreSQL and a restricted login")
class FoundationPostgreSQL(TestCase):
    def test_authenticated_pool_isolation_and_rollback(self):
        password = "synthetic-foundation-password"
        nonce = uuid4().hex[:12]
        admin_url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
        with psycopg.connect(admin_url.render_as_string(hide_password=False)) as admin:
            accounts = []
            for suffix, role in (("a", "coordinator"), ("b", "coordinator"), ("viewer", "viewer")):
                group = f"Synthetic foundation {nonce}-{suffix}"
                tenant = admin.execute("INSERT INTO shgs(name) VALUES (%s) RETURNING id", (group,)).fetchone()[0]
                email = f"{nonce}-{suffix}@synthetic.invalid"
                actor = admin.execute("""
                    INSERT INTO users(shg_id,email,full_name,password_hash,role)
                    VALUES (%s,%s,%s,%s,%s) RETURNING id
                """, (tenant, email, group, password_hash(password), role)).fetchone()[0]
                accounts.append((tenant, actor, email, group))
            original = admin.execute("SELECT customer_name FROM orders ORDER BY id LIMIT 1").fetchone()[0]
            order_id, existing_tenant = admin.execute("SELECT id,shg_id FROM orders ORDER BY id LIMIT 1").fetchone()

        base = "/api/v1"
        with patch.dict(os.environ, {"DATABASE_URL": os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            app = create_app()
        sessions = app.state.sessions
        connection_ids = set()

        @event.listens_for(sessions.kw["bind"], "checkout")
        def capture_connection(connection, *args):
            connection_ids.add(connection.info.backend_pid)

        with TestClient(app) as client:
            self.assertEqual(client.get("/ready").status_code, 200)
            bad = client.post(base + "/auth/login", json={"email": accounts[0][2], "password": "wrong"})
            self.assertEqual(bad.status_code, 401)
            self.assertEqual(bad.json()["detail"]["requestId"], bad.headers["X-Request-ID"])
            viewer = client.post(base + "/auth/login", json={"email": accounts[2][2], "password": password})
            self.assertEqual(viewer.status_code, 401)
            self.assertEqual(client.get(base + "/auth/me").status_code, 401)
            for tenant, _, email, group in accounts[:2]:
                login = client.post(base + "/auth/login", json={"email": email, "password": password})
                self.assertEqual(login.status_code, 200, login.text)
                headers = {"Authorization": "Bearer " + login.json()["token"], "X-SHG-ID": str(existing_tenant)}
                me = client.get(base + "/auth/me", headers=headers)
                self.assertEqual(me.json()["group"], group)
                self.assertEqual(client.get(base + f"/orders/{order_id}", headers=headers).status_code, 404)
                with sessions.begin() as db:
                    self.assertEqual(db.execute(text("SELECT count(*) FROM shgs")).scalar_one(), 0)
                    db.execute(text("SELECT set_config('yuktiflow.shg_id', :scope, true)"), {"scope": str(tenant)})
                    self.assertEqual(db.execute(text("""
                        UPDATE orders SET customer_name = 'Foreign write' WHERE id=:id
                    """), {"id": order_id}).rowcount, 0)
                    with self.assertRaises(DBAPIError):
                        with db.begin_nested():
                            db.execute(text("UPDATE users SET role='coordinator' WHERE shg_id=:scope"),
                                       {"scope": tenant})
                self.assertEqual(client.post(base + "/auth/logout", headers=headers).status_code, 200)
                self.assertEqual(client.get(base + "/auth/me", headers=headers).status_code, 401)
            with self.assertRaisesRegex(RuntimeError, "Synthetic rollback"):
                with sessions.begin() as db:
                    db.execute(text("SELECT set_config('yuktiflow.shg_id', :scope, true)"),
                               {"scope": str(existing_tenant)})
                    self.assertEqual(db.execute(text("""
                        UPDATE orders SET customer_name='Synthetic rollback' WHERE id=:id
                    """), {"id": order_id}).rowcount, 1)
                    raise RuntimeError("Synthetic rollback")
            with sessions.begin() as db:
                self.assertEqual(db.execute(text("SELECT count(*) FROM orders")).scalar_one(), 0)
                db.execute(text("SELECT set_config('yuktiflow.shg_id', :scope, true)"),
                           {"scope": str(existing_tenant)})
                self.assertEqual(db.execute(text("SELECT customer_name FROM orders WHERE id=:id"),
                                            {"id": order_id}).scalar_one(), original)
            self.assertEqual(len(connection_ids), 1)

    def test_expired_session_is_denied_by_api(self):
        clock = [100]
        with patch.dict(os.environ, {"DATABASE_URL": os.environ["YUKTI_RUNTIME_TEST_URL"],
                                     "YUKTIFLOW_SESSION_TTL_SECONDS": "60"}):
            with patch("backend_pg.main.Sessions", side_effect=lambda **kwargs: Sessions(clock=lambda: clock[0], **kwargs)):
                app = create_app()
        with TestClient(app) as client:
            login = client.post("/api/v1/auth/login", json={
                "email": "coordinator@synthetic.invalid", "password": "yukti-demo"
            })
            self.assertEqual(login.status_code, 200, login.text)
            headers = {"Authorization": "Bearer " + login.json()["token"]}
            self.assertEqual(client.get("/api/v1/auth/me", headers=headers).status_code, 200)
            clock[0] += 60
            expired = client.get("/api/v1/auth/me", headers=headers)
            self.assertEqual(expired.status_code, 401)
            self.assertEqual(expired.json()["detail"]["requestId"], expired.headers["X-Request-ID"])

    def test_owner_login_is_rejected(self):
        with TestClient(create_app()) as client:
            result = client.get("/ready")
            self.assertEqual(result.status_code, 503)
            self.assertEqual(result.json()["detail"]["code"], "unsafe_database_role")
            result = client.post("/api/v1/auth/login", json={
                "email": "coordinator@synthetic.invalid", "password": "yukti-demo"
            })
            self.assertEqual(result.status_code, 503)
