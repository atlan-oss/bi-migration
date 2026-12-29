"""A read-only loopback server for one project's dashboard pages."""
import http.client
import json
import os
import re
import secrets
import socketserver
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.dont_write_bytecode = True
from board import Dashboard, Problem, STATE
from page import document, project_files, snapshot

IDLE_SECONDS = 20 * 60


class Server(ThreadingHTTPServer):
    def server_bind(self):
        # http.server asks the network for this computer's name here, which takes many seconds behind some VPNs.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # The request path contains the local page key.

    def send(self, status, body=b"", kind="text/plain", policy="default-src 'none'", etag=None):
        self.send_response(status)
        for name, value in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))),
                            ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                            ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", policy + "; frame-ancestors 'self'")):
            self.send_header(name, value)
        if etag:
            self.send_header("ETag", etag)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        server = self.server
        if self.headers.get_all("Host") != ["127.0.0.1:" + str(server.server_port)]:
            return self.send(421)
        prefix = "/" + server.key + "/"
        if not self.path.startswith(prefix):
            return self.send(404)
        route = self.path[len(prefix):]
        if route == "ping":
            return self.send(204)
        match = re.fullmatch(r"([a-z0-9-]{1,100})/(data)?", route)
        if not match:
            return self.send(404)
        folder = server.home / "dashboards" / match[1]
        try:
            files = project_files(folder)
        except (OSError, RuntimeError, Problem):
            return self.send(404)
        if not files[0].is_file():
            return self.send(404)
        server.touched = time.monotonic()
        try:
            stamps = [p.stat() for p in files if p.exists()]
            etag = '"' + '-'.join(f'{s.st_ino}.{s.st_mtime_ns}.{s.st_size}' for s in stamps) + '"'
            if match[2] and self.headers.get("If-None-Match") == etag:
                return self.send(304, etag=etag)
            data = snapshot(Dashboard(folder))
            if match[2]:
                return self.send(200, json.dumps(data, allow_nan=False).encode(), "application/json", etag=etag)
            html, policy = document(data, live=True)
            return self.send(200, html.encode(), "text/html", policy)
        except (OSError, Problem, ValueError, TypeError, KeyError):
            return self.send(503, b"This dashboard could not be read. Try again shortly.")


def lock(handle):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def serve(home):
    record = home / ".page-address"
    with (home / ".page-lock").open("ab") as handle:
        try:
            lock(handle)
        except (BlockingIOError, PermissionError):
            return  # Another start owns the lock and will publish the address.
        with Server(("127.0.0.1", 0), Handler) as server:
            server.home = home
            server.key = secrets.token_urlsafe(24)
            fd, tmp = tempfile.mkstemp(dir=home, prefix=".page-")
            try:
                with os.fdopen(fd, "w", encoding="ascii") as out:
                    out.write(f"{server.server_port}/{server.key}")
                os.replace(tmp, record)
                server.timeout = 1
                server.touched = time.monotonic()
                while record.is_file() and time.monotonic() - server.touched < IDLE_SECONDS:
                    server.handle_request()
            finally:
                Path(tmp).unlink(missing_ok=True)
                record.unlink(missing_ok=True)


def running(record):
    if record.is_symlink() or not record.is_file():
        return None
    found = re.fullmatch(r"([1-9][0-9]{0,4})/([A-Za-z0-9_-]{32})", record.read_text(encoding="ascii"))
    if not found or int(found[1]) > 65535:
        return None
    conn = http.client.HTTPConnection("127.0.0.1", int(found[1]), timeout=1)
    try:
        conn.request("GET", "/" + found[2] + "/ping")
        if conn.getresponse().status == 204:
            return f"http://127.0.0.1:{found[1]}/{found[2]}/"
    except (OSError, http.client.HTTPException):
        pass
    finally:
        conn.close()


def address(project):
    home = project / STATE
    record = home / ".page-address"
    try:
        if home.resolve() != home or (home / ".page-lock").is_symlink():
            return None
        current = running(record)
        if current:
            return current
        detached = {"creationflags": subprocess.DETACHED_PROCESS} if os.name == "nt" else {"start_new_session": True}
        child = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), str(home)],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detached)
        for _ in range(50):
            current = running(record)
            if current:
                return current
            if child.poll() not in (None, 0):
                break
            time.sleep(0.05)
    except (OSError, ValueError):
        pass
    return None


if __name__ == "__main__":
    serve(Path(sys.argv[1]))
