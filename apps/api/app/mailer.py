"""Sends email. The rest of the API only knows `mailer()` and `Mailer.send`, never a provider.

  * SMTP, which every email provider offers. Settings: SMTP_HOST, SMTP_PORT (587 or 465), SMTP_USERNAME, SMTP_PASSWORD,
    MAIL_FROM. The connection is always encrypted, except to a server on this machine.
  * On a developer's machine without SMTP_HOST: each email is saved as a text file in apps/api/.outbox (or MAIL_OUTBOX).
    Production never does this. Without SMTP settings it sends nothing, and sign-up is closed.

Another way of sending needs one more class with a `send` method, chosen in `mailer()`.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from .security import is_production

log = logging.getLogger("brainbridge")

TIMEOUT_SECONDS = 10
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
_INTERNAL_ENDINGS = ("localhost", "localdomain", "local", "internal", "intranet", "private", "corp", "home", "lan")


class MailError(Exception):
    """The email was not sent. The message contains no address and no part of the email."""


class Mailer(Protocol):
    def send(self, to: str, subject: str, text: str) -> None: ...


class SmtpMailer:
    def send(self, to: str, subject: str, text: str) -> None:
        sender = os.environ["MAIL_FROM"]
        try:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = sender, to, subject
            msg["Date"], msg["Message-ID"] = formatdate(), make_msgid(domain=parseaddr(sender)[1].rpartition("@")[2])
            msg.set_content(text)
            with self._connect() as server:
                if os.environ.get("SMTP_USERNAME"):
                    server.login(os.environ["SMTP_USERNAME"], os.environ.get("SMTP_PASSWORD", ""))
                server.send_message(msg, parseaddr(sender)[1], [to])
        except (OSError, smtplib.SMTPException, ValueError) as e:
            # Texts of these errors can contain the address, so only the kind and the server's code are kept.
            raise MailError(f"{type(e).__name__} {getattr(e, 'smtp_code', '')}".strip()) from None

    @staticmethod
    def _connect() -> smtplib.SMTP:
        host, port = os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT") or 587)
        context = ssl.create_default_context()  # checks the server's certificate
        if port == 465:
            return smtplib.SMTP_SSL(host, port, timeout=TIMEOUT_SECONDS, context=context)
        server = smtplib.SMTP(host, port, timeout=TIMEOUT_SECONDS)
        try:
            server.ehlo()
            if server.has_extn("starttls") or host not in _LOCAL_HOSTS:
                server.starttls(context=context)  # fails if the server does not offer it, so nothing is sent unencrypted
                server.ehlo()
        except BaseException:
            server.close()
            raise
        return server


class OutboxMailer:
    """For development only."""

    def send(self, to: str, subject: str, text: str) -> None:
        folder = Path(os.environ.get("MAIL_OUTBOX") or Path(__file__).resolve().parents[1] / ".outbox")
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / f"{time.time_ns()}-{secrets.token_hex(3)}.txt"
        file.write_text(f"To: {to}\nSubject: {subject}\n\n{text}", encoding="utf8")
        log.warning("Development only: an email was saved to %s instead of being sent.", file)


def website_url() -> str:
    """Where links in emails point. Never taken from the request, whose Host header an attacker can choose."""
    return (os.environ.get("APP_URL") or ("" if is_production() else "http://localhost:3000")).strip().rstrip("/")


def _is_public_host(host: str) -> bool:
    """Judged by the name alone, without asking DNS."""
    host = host.lower().removesuffix(".")
    try:
        ip = ipaddress.ip_address(host)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        return ip.is_global and not ip.is_multicast
    except ValueError:
        pass
    labels = host.split(".")
    if len(labels) < 2 or not all(re.fullmatch(r"(?!-)[\w-]{1,63}(?<!-)", label) for label in labels):
        return False
    # Browsers read a name that ends in a number as an address: 127.1 and 0x7f.0.0.1 are this machine.
    return not re.fullmatch(r"\d+|0x[0-9a-f]*", labels[-1]) and labels[-1] not in _INTERNAL_ENDINGS and labels[-2:] != ["home", "arpa"]


def _website_url_problem() -> str | None:
    """A wrong address would send people links that lead nowhere, or to their own computer."""
    try:
        url = urlsplit(website_url())
        host = url.hostname or ""
    except ValueError:
        return "APP_URL is not a web address"
    if url.scheme not in ("https", "http") or not host or url.query or url.fragment:
        return "APP_URL is not a web address"
    if is_production():
        if url.scheme != "https":
            return "APP_URL must start with https:// in production"
        if not _is_public_host(host):
            return "APP_URL is not a public address. People outside your network could not open the links"
    return None


def problem() -> str | None:
    """What keeps email with a working link from being sent, naming settings only."""
    needed = ("SMTP_HOST", "MAIL_FROM") if is_production() or os.environ.get("SMTP_HOST") else ()
    missing = [n for n in needed if not os.environ.get(n)] + ([] if website_url() else ["APP_URL"])
    return f"{', '.join(missing)} not set" if missing else _website_url_problem()


def mailer() -> Mailer | None:
    """None when email cannot be sent. Callers must then refuse, not carry on without it."""
    if problem():
        return None
    return SmtpMailer() if os.environ.get("SMTP_HOST") else OutboxMailer()
