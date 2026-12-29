"""Google sign-in (OAuth 2.0) and the stored Gmail credentials.

How it fits together:
  1. The web app sends the user to Google's consent screen (start_sign_in).
  2. Google sends the browser back with a one-time code; we exchange it for
     tokens and read the verified email address from the ID token (finish_sign_in).
  3. The refresh token is encrypted and stored in google_accounts. Later, the
     sync job uses it to get short-lived access tokens without the user present.
"""

import json
import os
import re

from cryptography.fernet import Fernet
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow

from . import config

# oauthlib normally insists on https. Our redirect goes to http://localhost
# on this machine only, which Google allows for development.
if config.GOOGLE_REDIRECT_URI.startswith("http://localhost"):
    os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")
# Google may return the granted scopes in a different order or form; accept that.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")


def is_configured():
    """True once client_secret.json and the token encryption key are both in place."""
    return config.GOOGLE_CLIENT_SECRETS.exists() and bool(config.TOKEN_ENCRYPTION_KEY)


def _client_info():
    data = json.loads(config.GOOGLE_CLIENT_SECRETS.read_text())
    return data.get("web") or data.get("installed")


def _fernet():
    if not config.TOKEN_ENCRYPTION_KEY:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is missing from .env.")
    return Fernet(config.TOKEN_ENCRYPTION_KEY.encode())


def encrypt(text):
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token):
    return _fernet().decrypt(token.encode()).decode()


# ---------------------------------------------------------------- sign-in

def start_sign_in():
    """Returns (url to send the browser to, state, code_verifier). Keep the last two
    in the session: they prove the callback belongs to this sign-in attempt."""
    flow = Flow.from_client_secrets_file(
        str(config.GOOGLE_CLIENT_SECRETS), scopes=config.GOOGLE_SCOPES,
        redirect_uri=config.GOOGLE_REDIRECT_URI,
    )
    url, state = flow.authorization_url(
        access_type="offline",  # ask for a refresh token, so syncing works later
        prompt="consent",       # ...and ask every time, so Google always sends one
        include_granted_scopes="true",
    )
    return url, state, flow.code_verifier


def finish_sign_in(callback_url, state, code_verifier):
    """Exchange Google's code for tokens. Returns a dict with the verified identity."""
    flow = Flow.from_client_secrets_file(
        str(config.GOOGLE_CLIENT_SECRETS), scopes=config.GOOGLE_SCOPES,
        redirect_uri=config.GOOGLE_REDIRECT_URI, state=state,
    )
    flow.code_verifier = code_verifier
    flow.fetch_token(authorization_response=callback_url)
    credentials = flow.credentials
    claims = id_token.verify_oauth2_token(credentials.id_token, Request(), _client_info()["client_id"],
                                          clock_skew_in_seconds=30)  # tolerate small clock drift (common in WSL)
    if not claims.get("email_verified"):
        raise ValueError("Google says this email address is not verified.")
    return {"sub": claims["sub"], "email": claims["email"].lower(),
            "name": claims.get("name") or claims["email"], "refresh_token": credentials.refresh_token}


def user_id_for_email(email):
    """A readable user id from an email address, e.g. alice.test@gmail.com -> alice.test"""
    return re.sub(r"[^a-z0-9._-]", "", email.split("@")[0].lower()) or "user"


def save_account(conn, identity):
    """Create or update the user and their Google account. Returns the user id."""
    row = conn.execute("SELECT user_id FROM google_accounts WHERE google_sub = %s",
                       (identity["sub"],)).fetchone()
    if row:
        user_id = row[0]
    else:
        user_id, suffix = user_id_for_email(identity["email"]), 1
        base = user_id
        while conn.execute("SELECT 1 FROM users WHERE user_id = %s", (user_id,)).fetchone():
            suffix += 1
            user_id = f"{base}{suffix}"  # alice.test is taken: use alice.test2
        conn.execute("INSERT INTO users (user_id, display_name) VALUES (%s, %s)",
                     (user_id, identity["name"]))
    if not identity.get("refresh_token"):
        raise ValueError("Google did not send a refresh token. Remove the app's access in your "
                         "Google account settings and sign in again.")
    conn.execute(
        """INSERT INTO google_accounts (user_id, google_sub, email, refresh_token_encrypted)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (user_id) DO UPDATE
           SET refresh_token_encrypted = EXCLUDED.refresh_token_encrypted, email = EXCLUDED.email""",
        (user_id, identity["sub"], identity["email"], encrypt(identity["refresh_token"])),
    )
    return user_id


# ---------------------------------------------------------------- Gmail credentials

def credentials_for(conn, user_id):
    """Credentials for the Gmail API, built from the stored refresh token.
    The Google library fetches a fresh access token automatically when needed."""
    row = conn.execute("SELECT refresh_token_encrypted FROM google_accounts WHERE user_id = %s",
                       (user_id,)).fetchone()
    if row is None:
        raise ValueError(f"{user_id} has not connected a Google account.")
    client = _client_info()
    # No scopes on refresh: the access token then carries exactly what the user granted.
    # (Asking for a scope they never granted, such as Drive before they re-consent,
    # would make Google refuse the refresh, and Gmail sync would stop too.)
    return Credentials(
        token=None, refresh_token=decrypt(row[0]), token_uri=client["token_uri"],
        client_id=client["client_id"], client_secret=client["client_secret"],
    )
