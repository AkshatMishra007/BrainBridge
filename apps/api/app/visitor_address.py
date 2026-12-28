"""Finds the network address of the person signing in or up, for the limits in login_guard.py.

Hosted, a request makes two hops: visitor -> website (Vercel) -> this API (another Vercel project). Vercel replaces
x-forwarded-for on each hop, so here it holds the website's address. The website therefore sends the visitor's address
in `x-bb-visitor`, signed with a secret both projects share (PROXY_SECRET, see apps/web/src/middleware.ts).

The signature covers the method, the path, the time, the address and a random number, and is accepted once. Used
signatures are remembered in PostgreSQL, so this holds for all API processes. What remains: somebody who can read the
traffic between the two projects and stop a request could use its header once, for one counted attempt. Whoever knows
PROXY_SECRET can sign anything.

In production the sign-in and sign-up requests of the website are the only ones accepted:
  1. A valid, recent signature that was not used before: the signed address counts.
  2. A genuine signature that is used or expired: somebody repeats a captured request. It counts under the address the
     request really came from, never under the visitor's.
  3. No signature or a wrong one: refused. It is a direct call to the API, or PROXY_SECRET differs between the projects.
Only in case 2 is x-forwarded-for read, and only on Vercel, which sets it itself.

On a developer's machine without these settings, the address of the connection counts.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import os
import time

import psycopg
from fastapi import Request

from .common import HttpError
from .security import is_production, keyed_hash, proxy_secret

log = logging.getLogger("brainbridge")

VISITOR_HEADER = "x-bb-visitor"
MAX_AGE_SECONDS = 300
_hint_given = False


def _normalised(raw: str) -> str | None:
    try:
        ip = ipaddress.ip_address(raw.strip())
    except ValueError:
        return None
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    # One IPv6 customer usually controls a whole /64 network, so it counts as one address.
    return str(ipaddress.ip_network(f"{ip}/64", strict=False)) if ip.version == 6 else str(ip)


def _signed_address(conn: psycopg.Connection, request: Request, secret: str) -> tuple[str | None, bool]:
    """(the signed address, whether the signature is genuine). A genuine but used or expired one gives no address."""
    parts = request.headers.get(VISITOR_HEADER, "").split("|")
    if len(parts) != 4:
        return None, False
    sent_at, address, nonce, signature = parts
    expected = hmac.new(secret.encode(), f"{request.method} {request.url.path}|{sent_at}|{address}|{nonce}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature.encode(), expected.encode()):
        return None, False
    if not sent_at.isdigit() or abs(time.time() - int(sent_at)) > MAX_AGE_SECONDS:
        return None, True
    # Kept with the sign-in counters until long after the signature has expired (see KEEP_HOURS in login_guard.py).
    first_use = conn.execute(
        "INSERT INTO login_attempts (key, attempts) VALUES (%s, 1) ON CONFLICT DO NOTHING", (keyed_hash("visitor", signature),)
    ).rowcount
    return (_normalised(address) if first_use else None), True


def _hint_about_missing_signature() -> None:
    global _hint_given
    if not _hint_given:
        _hint_given = True
        log.warning(
            "A sign-in or sign-up arrived without a valid signature from the website and was refused. If people cannot sign in "
            "through the website, PROXY_SECRET is missing there or differs from the API's. Otherwise it was a direct call."
        )


def visitor(conn: psycopg.Connection, request: Request) -> str:
    if not hasattr(request.state, "visitor"):  # once per request, because a signature works only once
        request.state.visitor = _visitor(conn, request)
    return request.state.visitor


def _visitor(conn: psycopg.Connection, request: Request) -> str:
    secret = proxy_secret()
    address, genuine = _signed_address(conn, request, secret) if secret else (None, False)
    if address:
        return address
    if is_production() and not genuine:
        _hint_about_missing_signature()
        raise HttpError(403, "Please use the BrainBridge website to sign in or sign up.")
    if os.environ.get("VERCEL"):
        return _normalised(request.headers.get("x-forwarded-for", "").split(",")[0]) or "unknown"
    host = request.client.host if request.client else "unknown"
    return _normalised(host) or host
