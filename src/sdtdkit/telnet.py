"""The dedicated server's telnet console.

The server sends two kinds of lines down the same socket: the command's own output (no timestamp)
and every log line the server writes meanwhile (timestamped). We split them, so a caller sees what
the command printed and, separately, any warnings or errors it caused.
"""

from __future__ import annotations

import socket
import time

from . import logs


class ConsoleError(Exception):
    pass


class Console:
    def __init__(self, port: int, host: str = "127.0.0.1", password: str = "", connect_timeout: float = 10):
        try:
            self.sock = socket.create_connection((host, port), timeout=connect_timeout)
        except OSError as e:
            raise ConsoleError(f"Cannot reach the telnet console on {host}:{port} ({e}). Is the server running and done loading?") from e
        self.buf = b""
        banner = self._read_until_quiet(quiet=0.4, max_wait=5)
        if "password" in banner.lower():
            if not password:
                raise ConsoleError("The telnet console asks for a password and none is configured.")
            self.sock.sendall(password.encode() + b"\r\n")
            reply = self._read_until_quiet(quiet=0.4, max_wait=5)
            if "incorrect" in reply.lower():
                raise ConsoleError("Telnet password was refused.")

    def _read_until_quiet(self, quiet: float, max_wait: float, min_wait: float = 0.0, until: str | None = None) -> str:
        start = time.monotonic()
        last = start
        chunks = []
        seen_until = until is None
        self.sock.settimeout(0.1)
        while True:
            now = time.monotonic()
            if now - start > max_wait:
                break
            if seen_until and now - last > quiet and now - start >= min_wait:
                break
            try:
                data = self.sock.recv(65536)
                if not data:
                    break
                chunks.append(data)
                last = time.monotonic()
                if not seen_until and until.encode() in b"".join(chunks):
                    seen_until = True
            except socket.timeout:
                continue
            except OSError:
                break
        return b"".join(chunks).decode("utf-8", errors="replace")

    def run(self, command: str, quiet: float = 0.8, max_wait: float = 30, min_wait: float = 0.0) -> dict:
        """Send one command. Waits until the command was acknowledged and output has gone quiet."""
        command = command.strip()
        self._read_until_quiet(quiet=0.15, max_wait=1)  # drop late output from the previous command
        self.sock.sendall(command.encode() + b"\r\n")
        raw = self._read_until_quiet(quiet=quiet, max_wait=max_wait, min_wait=min_wait, until="Executing command")
        acknowledged = "Executing command" in raw
        output, log_lines = [], []
        in_log = False  # stack-trace lines follow a timestamped log line and belong to it
        for line in raw.replace("\r", "").split("\n"):
            if not line.strip():
                continue
            if logs.TS.match(line):
                in_log = "Executing command '" not in line
                if in_log:
                    log_lines.append(line)
            elif in_log and (line.startswith((" ", "\t")) or line.lstrip().startswith("at ")):
                log_lines.append(line)
            else:
                in_log = False
                output.append(line)
        entries = logs.parse("\n".join(log_lines))
        problems = [e.text() for e in logs.problems(entries)]
        result = {"command": command, "acknowledged": acknowledged, "output": output}
        if problems:
            result["log_problems"] = problems
        if not acknowledged:
            result["note"] = ("The server never echoed 'Executing command'. It may still be loading, the command may "
                              "have been dropped (retry, or change its length), or the console is busy.")
        return result

    def close(self):
        try:
            self.sock.sendall(b"exit\r\n")
        except OSError:
            pass
        self.sock.close()


def run_commands(port: int, commands: list[str], password: str = "", **kw) -> list[dict]:
    c = Console(port, password=password)
    try:
        return [c.run(cmd, **kw) for cmd in commands]
    finally:
        c.close()
