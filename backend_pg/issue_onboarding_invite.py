"""Issue a short-lived invitation from an authorized operator shell."""

from getpass import getpass
from hashlib import sha256
import secrets

import psycopg

from backend_pg.core.config import postgres_url


def main():
    url = postgres_url(getpass("PostgreSQL operator URL: ")).set(drivername="postgresql")
    token = secrets.token_urlsafe(32)
    with psycopg.connect(url.render_as_string(hide_password=False)) as connection:
        connection.execute("""
            INSERT INTO public.onboarding_sessions(resume_token_hash,questionnaire_version,expires_at)
            VALUES (%s,1,now()+interval '24 hours')
        """, (sha256(token.encode()).digest(),))
    print("Single onboarding invitation. Share privately with the approved coordinator.")
    print(token)


if __name__ == "__main__":
    main()
