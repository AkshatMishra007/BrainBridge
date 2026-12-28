"""A tiny SMTP server for tests. It accepts emails and saves each one as a text file; it never forwards anything.

Alone, for the HTTP tests in hosted mode:  python tests/security/smtp_stub.py 2525 /tmp/bb-mail
"""
from __future__ import annotations

import email
import secrets
import socketserver
import sys
import threading
import time
from email import policy
from pathlib import Path


class _Session(socketserver.StreamRequestHandler):
    def say(self, line: str) -> None:
        self.wfile.write(line.encode() + b"\r\n")

    def handle(self) -> None:
        stub: SmtpStub = self.server.stub  # type: ignore[attr-defined]
        to: list[str] = []
        self.say("220 stub")
        while line := self.rfile.readline():
            text = line.decode("latin-1").strip()
            command = text[:4].upper()
            stub.commands.append(command)
            if command == "EHLO":
                self.say("250-stub")
                self.say("250 AUTH PLAIN")
            elif command == "RCPT":
                if stub.refuse:
                    self.say(f"550 no such mailbox {text}")
                    continue
                to.append(text[text.index("<") + 1:text.rindex(">")])
                self.say("250 ok")
            elif command == "AUTH":
                stub.logins.append(text)
                self.say("235 ok")
            elif command == "DATA":
                self.say("354 go on")
                data = b""
                while (part := self.rfile.readline()) != b".\r\n":
                    data += part[1:] if part.startswith(b"..") else part
                stub.received(to, data)
                to = []
                self.say("250 ok")
            elif command == "QUIT":
                self.say("221 bye")
                return
            else:
                self.say("250 ok")


class SmtpStub:
    def __init__(self, folder: Path, port: int = 0):
        self.folder, self.commands, self.logins, self.refuse = Path(folder), [], [], False
        self.folder.mkdir(parents=True, exist_ok=True)
        socketserver.ThreadingTCPServer.allow_reuse_address = True
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", port), _Session)
        self.server.daemon_threads = True
        self.server.stub = self  # type: ignore[attr-defined]
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def received(self, to: list[str], data: bytes) -> None:
        msg = email.message_from_bytes(data, policy=policy.default)
        text = msg.get_content().replace("\r\n", "\n")
        file = self.folder / f"{time.time_ns()}-{secrets.token_hex(3)}.txt"
        file.write_text(f"To: {', '.join(to)}\nSubject: {msg['subject']}\nFrom: {msg['from']}\n\n{text}", encoding="utf8")

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    SmtpStub(Path(sys.argv[2]), int(sys.argv[1]))
    print(f"Accepting emails on port {sys.argv[1]}, saving them in {sys.argv[2]}", flush=True)
    threading.Event().wait()
