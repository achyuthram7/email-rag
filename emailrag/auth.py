"""Password hashing for the web login.

Passwords are never stored. Only a scrypt hash is kept: a slow, salted
one-way function from Python's standard library, so a stolen database does
not reveal anyone's password.
"""

import base64
import hashlib
import hmac
import os

SCRYPT_SETTINGS = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


def hash_password(password):
    """Return a string like 'scrypt$<salt>$<hash>' that is safe to store."""
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT_SETTINGS)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password, stored):
    """True if the password matches the stored hash."""
    try:
        scheme, salt, expected = stored.split("$")
    except (AttributeError, ValueError):
        return False  # no password set, or a malformed value
    if scheme != "scrypt":
        return False
    digest = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), **SCRYPT_SETTINGS)
    return hmac.compare_digest(digest, base64.b64decode(expected))  # constant-time comparison
