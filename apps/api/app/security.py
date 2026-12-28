"""Passwords (scrypt) and signed session tokens.

Formats match the original TypeScript backend exactly, so existing password
hashes and session cookies stay valid after the switch:
  password: "scrypt$<salt hex>$<hash hex>"  (N=16384, r=8, p=1, 32 bytes; salt used as UTF-8 text)
  session:  "<userId>.<expiryMs>.<base64url HMAC-SHA256>"
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time

from psycopg.conninfo import conninfo_to_dict

SESSION_COOKIE = "bb_session"
SESSION_DAYS = 7
DEVICE_COOKIE = "bb_device"
DEVICE_DAYS = 180


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    parts = stored.split("$")
    if len(parts) != 3:
        return False
    _, salt, expected = parts
    digest = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1, dklen=32)
    return hmac.compare_digest(digest.hex(), expected)


MIN_SECRET_LENGTH = 32


class ConfigurationError(RuntimeError):
    """A setting is missing or unsafe. The message names the setting, never its value."""


def _database_is_local() -> bool:
    url = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
    if not url:
        return True  # embedded development database
    info = conninfo_to_dict(url)
    hosts = [str(info[k]) for k in ("host", "hostaddr") if info.get(k)] or [os.environ[k] for k in ("PGHOST", "PGHOSTADDR") if os.environ.get(k)]
    return all(h in ("localhost", "127.0.0.1", "::1") or h.startswith("/") for h in hosts)


def is_production() -> bool:
    """NODE_ENV=production is the explicit switch, the same one the website uses. Set it wherever the API serves real people,
    above all when its database runs on the same machine, because nothing else shows that. Vercel and a database on
    another machine always count as production, whatever NODE_ENV says, and so does a Blob token, which only hosted
    deployments have (same rule as secret() in apps/web/src/lib/auth.ts)."""
    explicit = os.environ.get("NODE_ENV", "").strip().lower() == "production"
    return explicit or any(os.environ.get(k) for k in ("VERCEL", "BLOB_READ_WRITE_TOKEN")) or not _database_is_local()


def uses_default_secret() -> bool:
    return not (os.environ.get("AUTH_SECRET") or os.environ.get("BLOB_READ_WRITE_TOKEN"))


def _secret() -> bytes:
    """Signs sessions, so whoever knows or guesses it can sign in as anybody. Production refuses a missing or short one."""
    name = "AUTH_SECRET" if os.environ.get("AUTH_SECRET") else "BLOB_READ_WRITE_TOKEN"
    value = os.environ.get(name) or ""
    if len(value.strip()) < MIN_SECRET_LENGTH and is_production():
        raise ConfigurationError(
            f"{name if value else 'AUTH_SECRET'} is {'too short' if value else 'not set'}. Set AUTH_SECRET in the API's environment to a "
            f"random value of at least {MIN_SECRET_LENGTH} characters (for example: openssl rand -hex 32) and restart."
        )
    if not value:
        return b"brainbridge-local-dev-secret"  # public, only for a developer's own machine
    if name == "AUTH_SECRET":
        return value.encode()
    # Older deployments without AUTH_SECRET: same derivation as the TypeScript backend, so their sessions stay valid.
    return hashlib.sha256(f"bb-session:{value}".encode()).hexdigest().encode()


def proxy_secret() -> str | None:
    """Shared with the website, which signs each visitor's address with it. A short one could be guessed from a single
    signature, so it counts as not set. Production cannot work without it: raises ConfigurationError."""
    value = os.environ.get("PROXY_SECRET", "")
    if len(value.strip()) >= MIN_SECRET_LENGTH:
        return value
    if is_production():
        raise ConfigurationError(
            f"PROXY_SECRET is {'too short' if value else 'not set'}. Set the same random value of at least {MIN_SECRET_LENGTH} characters "
            "in the API's and the website's environment (for example: openssl rand -hex 32) and restart both."
        )
    return None


def require_production_settings() -> None:
    """Called before the API touches the database. Raises ConfigurationError."""
    _secret()
    proxy_secret()


def _sign(payload: str) -> str:
    mac = hmac.new(_secret(), payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def create_session_token(user_id: str) -> str:
    payload = f"{user_id}.{int(time.time() * 1000) + SESSION_DAYS * 86_400_000}"
    return f"{payload}.{_sign(payload)}"


def keyed_hash(purpose: str, *parts: str) -> str:
    """A stable identifier for values that are easy to guess, such as emails and network addresses. Without the server
    secret nobody can test guesses against a leaked database, which a plain hash would allow."""
    return hmac.new(_secret(), "\x1f".join((purpose, *parts)).encode(), hashlib.sha256).hexdigest()


def create_device_token(email: str) -> str:
    """Marks a browser that has signed in to this account. It is not a session: it only gives the browser its own
    allowance of sign-in attempts (see login_guard.py). It contains no name, email or user ID."""
    payload = f"{int(time.time())}.{secrets.token_urlsafe(16)}"
    return f"{payload}.{_sign(f'device|{email}|{payload}')}"


def read_device_token(token: str | None, email: str) -> str | None:
    """The browser's random ID, if the token is genuine, recent and was issued for this account."""
    parts = (token or "").split(".")
    if len(parts) != 3:
        return None
    issued, device, sig = parts
    if not hmac.compare_digest(sig.encode(), _sign(f"device|{email}|{issued}.{device}").encode()):
        return None
    return device if int(issued) > time.time() - DEVICE_DAYS * 86_400 else None


def session_fingerprint(token: str) -> str:
    """Identifies a session in revoked_sessions. Built without the signature, so the stored value cannot sign anyone in."""
    return hashlib.sha256(token.rpartition(".")[0].encode()).hexdigest()


def session_expiry(token: str) -> float:
    """Expiry of an already validated token, in seconds since 1970."""
    return int(token.split(".")[1]) / 1000


def session_issued(token: str) -> float:
    """When an already validated token was issued, in seconds since 1970."""
    return session_expiry(token) - SESSION_DAYS * 86_400


def read_session_token(token: str | None) -> str | None:
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    user_id, exp, sig = parts
    if not hmac.compare_digest(sig.encode(), _sign(f"{user_id}.{exp}").encode()):
        return None
    try:
        if int(exp) < time.time() * 1000:
            return None
    except ValueError:
        return None
    return user_id
