#!/usr/bin/env python3
"""Local development server for PHOTO OSINT ARENA.

Serves the static frontend from ./frontend and reverse-proxies /api/* to the FastAPI
backend (default http://127.0.0.1:8000). Because the browser talks to a single origin,
no CORS setup is needed for local use and the same-origin API base "/api/v1" works.

Usage:
    python scripts/dev_server.py                 # http://localhost:3000 -> backend :8000
    python scripts/dev_server.py --port 5500 --backend http://127.0.0.1:8001

This script uses only the Python standard library. It is for local development only.
In production the frontend is served by Netlify and talks directly to Render.
"""
from __future__ import annotations

import argparse
import http.client
import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
MAX_PROXY_BODY = 20 * 1024 * 1024
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade", "content-length", "content-encoding"}


def make_handler(backend_url: str):
    backend = urlsplit(backend_url)
    if backend.scheme not in ("http", "https") or not backend.hostname:
        raise SystemExit(f"Invalid --backend URL: {backend_url}")
    backend_host = backend.hostname
    backend_port = backend.port or (443 if backend.scheme == "https" else 80)
    backend_prefix = backend.path.rstrip("/")

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(FRONTEND), **kwargs)

        def log_message(self, fmt, *args):  # concise request log
            if self.path.startswith("/api/"):
                sys.stderr.write("[proxy] %s %s\n" % (self.command, self.path))
            else:
                sys.stderr.write("[static] %s %s\n" % (self.command, self.path))

        def _proxy(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_PROXY_BODY:
                self._json(413, {"detail": "Request body is too large for the local proxy."})
                return
            body = self.rfile.read(length) if length > 0 else None
            if self.command == "HEAD":
                body = None
            forwarded_headers = {}
            for name in ("Accept", "Content-Type", "Authorization"):
                value = self.headers.get(name)
                if value:
                    forwarded_headers[name] = value
            if body is not None:
                forwarded_headers["Content-Length"] = str(len(body))
            target_path = backend_prefix + self.path
            connection_class = http.client.HTTPSConnection if backend.scheme == "https" else http.client.HTTPConnection
            connection = connection_class(backend_host, backend_port, timeout=90)
            try:
                connection.request(self.command, target_path, body=body, headers=forwarded_headers)
                response = connection.getresponse()
                payload = response.read()
                self.send_response(response.status, response.reason)
                for name, value in response.getheaders():
                    if name.lower() in HOP_BY_HOP or name.lower() == "server" or name.lower() == "date":
                        continue
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(payload)
            except (ConnectionError, TimeoutError, OSError, http.client.HTTPException) as exc:
                self._json(502, {"detail": f"Local proxy could not reach the backend at {backend_url}: {exc.__class__.__name__}"})
            finally:
                connection.close()

        def _json(self, status: int, data: dict):
            payload = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if self.path == "/api" or self.path.startswith("/api/"):
                return self._proxy()
            return super().do_GET()

        def do_HEAD(self):
            if self.path == "/api" or self.path.startswith("/api/"):
                return self._proxy()
            return super().do_HEAD()

        def do_POST(self):
            if self.path.startswith("/api/"):
                return self._proxy()
            self.send_error(405, "Method Not Allowed")

        def do_PATCH(self):
            if self.path.startswith("/api/"):
                return self._proxy()
            self.send_error(405, "Method Not Allowed")

        def do_PUT(self):
            if self.path.startswith("/api/"):
                return self._proxy()
            self.send_error(405, "Method Not Allowed")

        def do_DELETE(self):
            if self.path.startswith("/api/"):
                return self._proxy()
            self.send_error(405, "Method Not Allowed")

        def do_OPTIONS(self):
            if self.path.startswith("/api/"):
                return self._proxy()
            self.send_error(405, "Method Not Allowed")

        def end_headers(self):
            # Never cache HTML/JS/CSS during development.
            if not self.path.startswith("/api/"):
                self.send_header("Cache-Control", "no-store")
            super().end_headers()

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description="PHOTO OSINT ARENA local dev server (static frontend + API proxy)")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--backend", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.backend))
    print(f"PHOTO OSINT ARENA dev server: http://localhost:{args.port}  (API proxy -> {args.backend})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dev server.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
