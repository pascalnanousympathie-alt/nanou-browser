"""Dedicated reviewed-source Docker gateway. Run only on a separate authorized Linux host.

Loopback only; an operator-managed HTTPS reverse proxy must enforce TLS,
request limits and network access. Not for hostile arbitrary code.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import re

from private_worker import execute, IMAGE_ID, MAX_SOURCE

TOKEN = re.compile(r"[A-Za-z0-9_-]{43,128}\Z", re.ASCII)
DIGEST = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
MAX_REQUEST = 128 * 1024


@dataclass(frozen=True)
class Settings:
    token: str
    image: str
    reviewed: frozenset[str]

    def __post_init__(self):
        if (not TOKEN.fullmatch(self.token) or not IMAGE_ID.fullmatch(self.image)
                or not 1 <= len(self.reviewed) <= 32
                or not all(DIGEST.fullmatch(x) for x in self.reviewed)):
            raise ValueError("Invalid dedicated worker configuration.")

    @classmethod
    def from_environment(cls):
        if os.environ.get("NANOU_PRIVATE_WORKER_GATEWAY_ENABLED") != "true":
            raise ValueError("Dedicated worker gateway disabled.")
        if any(os.environ.get(k) for k in ("NANOU_AGENT_API_KEY", "NANOU_LLM_API_KEY",
                                         "NANOU_PRIVATE_MCP_TOKEN", "NANOU_PRIVATE_WORKSPACE_DATABASE_URL",
                                         "NANOU_PRIVATE_WORKSPACE_ENCRYPTION_KEY")):
            raise ValueError("Worker must not share browser credentials or workspace configuration.")
        return cls(os.environ.get("NANOU_PRIVATE_WORKER_AUTH_TOKEN", ""),
                   os.environ.get("NANOU_PRIVATE_WORKER_IMAGE_ID", ""),
                   frozenset(os.environ.get("NANOU_PRIVATE_WORKER_REVIEWED_SHA256", "").split(",")))


def authorized(settings, authorization):
    return (isinstance(authorization, str) and authorization.isascii()
            and hmac.compare_digest(authorization, "Bearer " + settings.token))


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON key.")
        value[key] = item
    return value


def dispatch(settings, authorization, raw, runner=execute):
    if not authorized(settings, authorization):
        return 401, {"error": "Unauthorized."}
    try:
        if not isinstance(raw, bytes) or not 1 <= len(raw) <= MAX_REQUEST:
            raise ValueError
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
        if not isinstance(payload, dict) or set(payload) != {"source", "timeout_seconds"}:
            raise ValueError
        source, timeout = payload["source"], payload["timeout_seconds"]
        if not isinstance(source, str) or not 1 <= len(source) <= MAX_SOURCE:
            raise ValueError
        data = source.encode("utf-8")
        if not 1 <= len(data) <= MAX_SOURCE or b"\0" in data or type(timeout) is not int or not 1 <= timeout <= 20:
            raise ValueError
    except (TypeError, ValueError, UnicodeError, RecursionError):
        return 400, {"error": "Invalid reviewed-source request."}
    if sha256(data).hexdigest() not in settings.reviewed:
        return 403, {"error": "Source digest not approved."}
    try:
        return 200, runner(settings.image, data, timeout)
    except Exception:
        return 503, {"error": "Dedicated worker unavailable."}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *_):
        # Request paths, headers and submitted source are never logged here.
        pass

    def reply(self, status, payload):
        data = json.dumps(payload, ensure_ascii=True).encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def do_GET(self):
        if self.path != "/v1/status":
            return self.reply(404, {"error": "Unknown endpoint."})
        auth = self.headers.get_all("Authorization", [])
        if len(auth) != 1 or not authorized(self.server.settings, auth[0]):
            return self.reply(401, {"error": "Unauthorized."})
        if (self.headers.get_all("Content-Length", []) not in ([], ["0"])
                or self.headers.get_all("Transfer-Encoding")):
            return self.reply(400, {"error": "Invalid status request framing."})
        # This endpoint never invokes the runner or reveals reviewed digests.
        return self.reply(200, {"status": "gateway_authenticated",
                                "protocol": "nanou-reviewed-worker-v1"})

    def do_POST(self):
        if self.path != "/v1/execute":
            return self.reply(404, {"error": "Unknown endpoint."})
        auth = self.headers.get_all("Authorization", [])
        if len(auth) != 1 or not authorized(self.server.settings, auth[0]):
            return self.reply(401, {"error": "Unauthorized."})
        sizes = self.headers.get_all("Content-Length", [])
        types = self.headers.get_all("Content-Type", [])
        if (len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,6}", sizes[0])
                or not 1 <= int(sizes[0]) <= MAX_REQUEST
                or types != ["application/json"] or self.headers.get_all("Transfer-Encoding")):
            return self.reply(400, {"error": "Invalid request framing."})
        try:
            raw = self.rfile.read(int(sizes[0]))
            if len(raw) != int(sizes[0]):
                return self.reply(400, {"error": "Incomplete request."})
        except OSError:
            self.close_connection = True
            return
        status, value = dispatch(self.server.settings, auth[0], raw, self.server.runner)
        return self.reply(status, value)


class Gateway(HTTPServer):
    # One request at a time. The Docker runner also independently enforces resource bounds.
    def __init__(self, settings, port=8767, runner=execute):
        self.settings, self.runner = settings, runner
        super().__init__(("127.0.0.1", port), Handler)


def main():
    settings = Settings.from_environment()
    with Gateway(settings) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
