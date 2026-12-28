"""Two separate API processes on one database, as when a host runs several copies. Nothing is shared but PostgreSQL.

Each test starts from an empty counter table and talks to both processes over HTTP in hosted mode. The caller's own address
is what Vercel would report in x-forwarded-for; the visitor's address travels in the signed header, as sent by the website.
"""
from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import psycopg
import pytest
from conftest import API_DIR, PASSWORD
from smtp_stub import SmtpStub
from test_login_hosted import SECRET, sign

VISITOR, CALLER = "203.0.113.7", "192.0.2.66"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def servers(app, make_database, tmp_path_factory):
    """Starts both at the same moment on an empty database, which also covers a simultaneous first start."""
    url = make_database()
    env = {k: v for k, v in os.environ.items() if k not in ("NODE_ENV", "GEMINI_API_KEY", "GROQ_API_KEY", "POSTGRES_URL")}
    stub = SmtpStub(tmp_path_factory.mktemp("mail"))
    env |= {"SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(stub.port), "MAIL_FROM": "no-reply@bb.example", "APP_URL": "https://bb.example"}
    env |= {"DATABASE_URL": url, "VERCEL": "1", "AUTH_SECRET": "a" * 40, "PROXY_SECRET": SECRET, "DEMO_DATA": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    log = open(tmp_path_factory.mktemp("servers") / "log.txt", "w+")
    ports = [free_port(), free_port()]
    started = [
        subprocess.Popen([sys.executable, "-m", "uvicorn", "index:app", "--port", str(p)], cwd=API_DIR, env=env, stdout=log, stderr=log)
        for p in ports
    ]
    try:
        for p in ports:
            deadline = time.time() + 60
            while True:
                try:
                    if httpx.get(f"http://127.0.0.1:{p}/api/healthz", timeout=5).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.time() > deadline or any(s.poll() is not None for s in started):
                    log.seek(0)
                    pytest.fail(f"The API did not start:\n{log.read()[-2000:]}")
                time.sleep(0.2)
        assert started[0].pid != started[1].pid
        yield ports, url
    finally:
        for s in started:
            s.send_signal(signal.SIGTERM)
        for s in started:
            s.wait(15)
        log.close()
        stub.close()


@pytest.fixture()
def api(servers):
    ports, url = servers

    class Api:
        def sql(self, query, params=()):
            with psycopg.connect(url, autocommit=True) as conn:
                cur = conn.execute(query, params)
                return cur.fetchall() if cur.description else None

        def send(self, process, header, email="nina@acme.test", password="wrong-password", caller=CALLER, path="login"):
            body = {"name": "New Person", "organization": "Signup Test", "email": email, "password": password}
            return httpx.post(
                f"http://127.0.0.1:{ports[process]}/api/auth/{path}", json=body, timeout=30, headers={"x-forwarded-for": caller, "x-bb-visitor": header},
            ).status_code

        def charged(self, address, kind="address"):
            """Attempts counted against an address, read from the shared table."""
            import hashlib
            import hmac

            key = hmac.new(b"a" * 40, "\x1f".join(("login", kind, address)).encode(), hashlib.sha256).hexdigest()
            return (self.sql("SELECT attempts FROM login_attempts WHERE key = %s", (key,)) or [(0,)])[0][0]

    a = Api()
    a.sql("DELETE FROM login_attempts")
    return a


def at_once(jobs):
    """Runs all jobs at the same moment: each thread waits until all of them are ready."""
    barrier = threading.Barrier(len(jobs))

    def run(job):
        barrier.wait()
        return job()

    with ThreadPoolExecutor(len(jobs)) as pool:
        return list(pool.map(run, jobs))


def test_a_header_accepted_by_one_process_is_not_accepted_by_the_other(api):
    header = sign(VISITOR)
    assert api.send(0, header, "a@x.test") == 401
    assert (api.charged(VISITOR), api.charged(CALLER)) == (1, 0)
    assert api.send(1, header, "b@x.test") == 401
    assert api.send(0, header, "c@x.test") == 401
    assert (api.charged(VISITOR), api.charged(CALLER)) == (1, 2)  # the copies were charged to whoever sent them


@pytest.mark.parametrize("round_", range(5))
def test_copies_arriving_at_both_processes_together_count_once(api, round_):
    header = sign(VISITOR)
    codes = at_once([lambda n=n: api.send(n % 2, header, f"p{n}@x.test") for n in range(16)])
    assert codes == [401] * 16
    assert (api.charged(VISITOR), api.charged(CALLER)) == (1, 15)


def test_replays_pause_the_caller_and_never_the_visitor(api):
    header = sign(VISITOR)
    codes = [api.send(n % 2, header, f"p{n}@x.test") for n in range(56)]
    assert codes == [401] * 51 + [429] * 5  # one for the visitor, fifty for the caller, then the caller waits
    assert api.charged(VISITOR) == 1
    for process in (0, 1):
        assert api.send(process, sign(VISITOR), password=PASSWORD) == 200


def test_real_visitors_stay_separate_across_processes(api):
    """Fresh headers for different visitors, all through the website and therefore from one and the same caller."""
    visitors = [f"198.51.100.{n}" for n in range(1, 13)]
    codes = at_once([lambda n=n, v=v: api.send(n % 2, sign(v), f"v{n}@x.test") for n, v in enumerate(visitors * 2)])
    assert codes == [401] * 24
    assert [api.charged(v) for v in visitors] == [2] * 12 and api.charged(CALLER) == 0


def test_both_processes_share_one_sign_in_limit(api):
    assert [api.send(n % 2, sign(VISITOR)) for n in range(8)] == [401] * 5 + [429] * 3


def test_both_processes_share_one_sign_up_limit(api):
    def go(n):
        return api.send(n % 2, sign(VISITOR, path="/api/auth/signup"), f"s{n}@signup.test", "longenough1", path="signup")

    assert sorted(at_once([lambda n=n: go(n) for n in range(24)])) == [202] * 20 + [429] * 4
    assert api.sql("SELECT count(*) FROM pending_signups") == [(20,)]
