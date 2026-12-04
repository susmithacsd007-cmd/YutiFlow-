"""Local synthetic coordinator credentials for Stage 07 onboarding."""
import hashlib
import hmac
import secrets

ITERATIONS = 600_000


def password_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"stage07-pbkdf2${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        method, salt, expected = stored.split("$")
        if method != "stage07-pbkdf2":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS)
        return hmac.compare_digest(actual.hex(), expected)
    except ValueError:
        return False
