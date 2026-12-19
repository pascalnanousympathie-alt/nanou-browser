"""Opt-in synthetic human console, separate from MCP authentication.

Only a trusted, independently verified human login callback may issue its
session cookie. There is deliberately no login/issuance HTTP endpoint or
default deployment. Never configure a real credential-entry site here.
"""
from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
import hashlib
from html import escape
import secrets
from threading import Lock
import time
from urllib.parse import parse_qsl, urlsplit

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse
from starlette.routing import Route

from profile_vault import _origin
from public_runtime import PRINCIPAL, PublicSandboxRuntime
from public_profile_store import SandboxProfileStore
from tenant_policy import TenantContext, _resource

COOKIE = "__Host-nanou-human"
SECURITY_HEADERS = {
    "Cache-Control": "no-store, private, max-age=0",
    "Pragma": "no-cache",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
MAX_FORM = 8192
LOGIN_IDLE_SECONDS = 600
LOGIN_MAX_SECONDS = 3600
_DEFAULT_LIFETIME = object()


@dataclass
class _HumanSession:
    ctx: TenantContext
    csrf: str
    expires: float
    absolute_expiry: float


class HumanSessions:
    """Process-local bounded sessions, NOT an OAuth implementation."""

    def __init__(self):
        self._lock = Lock()
        self._sessions = {}

    @staticmethod
    def _digest(token):
        return hashlib.sha256(token.encode("ascii")).hexdigest()

    def attach_after_verified_login(self, response, ctx, *, ttl_seconds=_DEFAULT_LIFETIME):
        """Only call after separately verified, interactive human authentication.

        The trusted callback must map an immutable verified identity to ctx,
        never accept a subject from the user or use an MCP access token.
        """
        if (PRINCIPAL.get() is not None or not isinstance(ctx, TenantContext)
                or (ttl_seconds is not _DEFAULT_LIFETIME and
                    (type(ttl_seconds) is not int or not 60 <= ttl_seconds <= 900))):
            raise ValueError("Independent human authentication required.")
        # Preserve any explicit fixed lifetime. Otherwise allow ten minutes
        # of inactivity and at most one hour per independent human login.
        lifetime = LOGIN_MAX_SECONDS if ttl_seconds is _DEFAULT_LIFETIME else ttl_seconds
        idle = LOGIN_IDLE_SECONDS if ttl_seconds is _DEFAULT_LIFETIME else ttl_seconds
        token = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self._lock:
            self._sessions = {k: v for k, v in self._sessions.items()
                              if v.expires > now and v.ctx != ctx}
            if len(self._sessions) >= 32:
                raise ValueError("Human session capacity reached.")
            self._sessions[self._digest(token)] = _HumanSession(
                ctx, secrets.token_urlsafe(32), now + idle, now + lifetime)
        response.set_cookie(COOKIE, token, secure=True, httponly=True,
                            samesite="strict", path="/", max_age=lifetime)

    def live_until(self, session, *, active=False):
        """Only verified, deliberate actions can prolong a current login."""
        with self._lock:
            now = time.monotonic()
            if (PRINCIPAL.get() is not None or session.expires <= now
                    or not any(v is session for v in self._sessions.values())):
                raise ValueError("Independent human login required.")
            if active:
                session.expires = min(session.absolute_expiry, max(session.expires, now + LOGIN_IDLE_SECONDS))
            return session.expires

    def get(self, request):
        if PRINCIPAL.get() is not None or request.headers.get("authorization") is not None:
            return None
        cookie_headers = request.headers.getlist("cookie")
        matches = [part.strip().partition("=")[2] for line in cookie_headers
                   for part in line.split(";") if part.strip().partition("=")[0] == COOKIE]
        if len(matches) != 1:
            return None
        token = matches[0]
        if len(token) != 43 or not token.isascii() or not all(c.isalnum() or c in "-_" for c in token):
            return None
        with self._lock:
            session = self._sessions.get(self._digest(token))
            return session if session and session.expires > time.monotonic() else None

    def prepare_form(self, session):
        with self._lock:
            if not any(v is session for v in self._sessions.values()) or session.expires <= time.monotonic():
                raise ValueError("Human login expired.")
            session.csrf = secrets.token_urlsafe(32)
            return session.csrf

    def consume_form(self, session, submitted):
        with self._lock:
            if (not any(v is session for v in self._sessions.values())
                    or session.expires <= time.monotonic() or not session.csrf
                    or not secrets.compare_digest(submitted.encode("utf-8"), session.csrf.encode("ascii"))):
                return False
            # One page submission only, even if the action subsequently fails.
            session.csrf = ""
            return True

    def revoke(self, ctx):
        """Internal callback on independently authenticated logout/revocation."""
        if PRINCIPAL.get() is not None or not isinstance(ctx, TenantContext):
            raise ValueError("Independent human authentication required.")
        with self._lock:
            self._sessions = {k: v for k, v in self._sessions.items() if v.ctx != ctx}


def _plain(message, status):
    return PlainTextResponse(message, status_code=status, headers=SECURITY_HEADERS)


def _exact_https_host(scope, host):
    hosts = [value for name, value in scope.get("headers", ()) if name.lower() == b"host"]
    return scope.get("scheme") == "https" and hosts == [host.encode("ascii")]


async def _form(request):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    if content_type != "application/x-www-form-urlencoded":
        raise ValueError("Unsupported form.")
    chunks = bytearray()
    async with asyncio.timeout(5):
        async for chunk in request.stream():
            chunks.extend(chunk)
            if len(chunks) > MAX_FORM:
                raise ValueError("Form too large.")
    pairs = parse_qsl(chunks.decode("utf-8"), keep_blank_values=True,
                      strict_parsing=True, max_num_fields=12, errors="strict")
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate form field.")
    return result


def _hidden(name, value):
    return '<input type="hidden" name="' + escape(name, quote=True) + '" value="' + escape(str(value), quote=True) + '">'


def _button_form(csrf, action, label, fields=None, extra="", confirm=False):
    inputs = _hidden("csrf", csrf) + _hidden("action", action)
    for key, value in (fields or {}).items():
        inputs += _hidden(key, value)
    if confirm:
        inputs += '<label class="confirm"><input type="checkbox" name="confirm" value="yes" required> I approve this specific test action.</label>'
    return '<form method="post" action="/human/action">' + inputs + extra + '<button>' + escape(label) + '</button></form>'


def create_human_console(runtime, store, sessions, *, console_origin, demo_origin, workspace=None):
    if (not isinstance(runtime, PublicSandboxRuntime) or not isinstance(store, SandboxProfileStore)
            or not isinstance(sessions, HumanSessions) or store.ledger is not runtime.gate.ledger
            or _origin(console_origin) != console_origin or _origin(demo_origin) != demo_origin
            or console_origin == demo_origin or store.test_origins != frozenset({demo_origin})):
        raise ValueError("Dedicated human-console and synthetic-site origins required.")
    host = urlsplit(console_origin).netloc
    if workspace is not None:
        from public_workspace import SandboxWorkspace
        if not isinstance(workspace, SandboxWorkspace) or workspace.ledger is not runtime.gate.ledger:
            raise ValueError("Dedicated sandbox workspace required.")

    async def render(session, *, notice="", frame=None, status_code=200):
        current = await runtime.human_status(session.ctx)
        profiles = await asyncio.to_thread(store.list_metadata, session.ctx)
        csrf = sessions.prepare_form(session)
        parts = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Nanou | Human sandbox</title>',
                 '<style>body{font:16px system-ui,sans-serif;max-width:1000px;margin:auto;padding:24px;background:#141414;color:#f5f5f5}section{border:1px solid #414141;padding:18px;border-radius:12px;margin:16px 0}h1,h2{margin:0 0 12px}p{line-height:1.5}form{margin:12px 0}button{background:#ff8a32;color:#171717;border:0;border-radius:8px;padding:10px 16px;font-weight:700;cursor:pointer}input,select{max-width:100%;padding:8px;margin:4px;color:#111;background:#fff;border-radius:6px}label.confirm{display:block;color:#ddd;margin:8px 0}img{max-width:100%;height:auto;border:1px solid #555}small{color:#ccc}code{overflow-wrap:anywhere}</style>',
                 '<h1>Nanou Browser | Human sandbox</h1><p>Independent human control. Synthetic site only. Never enter passwords, OTPs, payment details or personal information.</p>',
                 '<p>Approved test site: <code>' + escape(demo_origin) + '</code></p>',
                 '<p role="status">' + escape(notice) + '</p><section><h2>Browser control</h2>']
        if workspace is not None:
            parts.append('<p><a style="color:#ff9c50" href="/human/files">Open synthetic file workspace</a></p>')
        sid = current.get("session_id")
        lease = current.get("lease_id")
        if current.get("quarantined"):
            parts.append("<p>Browser cleanup is pending.</p>")
            if sid and lease:
                parts.append(_button_form(csrf, "release", "Retry close", {"session_id": sid, "lease_id": lease}, confirm=True))
        elif sid and lease:
            fields = {"session_id": sid, "lease_id": lease}
            parts.append("<p>Manual control active. MCP inspection and actions are blocked.</p>")
            offset = time.time() - time.monotonic()
            deadline = time.strftime("%H:%M:%S UTC", time.gmtime(offset + current["manual_until"]))
            login_end = time.strftime("%H:%M:%S UTC", time.gmtime(offset + session.absolute_expiry))
            parts.append("<p>Manual control ends at " + deadline +
                         ". Click, type, send a key or choose Continue to keep working. "
                         "Refreshing the screen does not extend control. "
                         "Sign in again by " + login_end + ".</p>")
            parts.append(_button_form(csrf, "continue", "Continue manual control", fields))
            if frame is not None:
                parts.append('<img alt="Private synthetic browser frame" src="data:image/png;base64,' +
                             base64.b64encode(frame).decode("ascii") + '">')
            parts.extend([
                _button_form(csrf, "frame", "Refresh screen", fields),
                _button_form(csrf, "click", "Click coordinates", fields,
                             '<label>X <input name="x" type="number" min="0" max="1279" required></label><label>Y <input name="y" type="number" min="0" max="799" required></label>'),
                _button_form(csrf, "text", "Type demo text", fields,
                             '<label>Synthetic text <input name="value" maxlength="256" autocomplete="off" required></label>'),
                _button_form(csrf, "key", "Send key", fields,
                             '<label>Key <select name="value"><option>Tab</option><option>Shift+Tab</option><option>Enter</option><option>Escape</option><option>Backspace</option><option>ArrowUp</option><option>ArrowDown</option></select></label>'),
                _button_form(csrf, "save", "Save encrypted test profile", {**fields, "origin": demo_origin}, confirm=True),
                _button_form(csrf, "release", "End control and close browser", fields, confirm=True),
            ])
        elif sid:
            parts.append(_button_form(csrf, "takeover", "Take manual control", {"session_id": sid}, confirm=True))
        else:
            parts.append("<p>No live browser. Create a test session through MCP, or restore an approved test profile below.</p>")
        parts.append("</section><section><h2>Encrypted test profiles</h2>")
        if not profiles:
            parts.append("<p>No saved profiles.</p>")
        for row in profiles:
            pid = row["profile_id"]
            parts.append("<p><code>" + escape(pid) + "</code> | expires " + escape(time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(row["expires_at"]))) + "</p>")
            if not sid:
                parts.append(_button_form(csrf, "restore", "Restore into private manual context",
                                          {"profile_id": pid, "origin": demo_origin}, confirm=True))
            parts.append(_button_form(csrf, "revoke", "Revoke saved test profile", {"profile_id": pid}, confirm=True))
        parts.append("</section><small>Revoking saved state does not revoke a third-party login session. This is a development sandbox.</small></html>")
        return HTMLResponse("".join(parts), status_code=status_code, headers=SECURITY_HEADERS)

    async def page(request):
        if not _exact_https_host(request.scope, host):
            return _plain("Not found.", 404)
        session = sessions.get(request)
        if not session:
            return _plain("Independent human login required.", 401)
        try:
            return await render(session)
        except Exception:
            return _plain("Sandbox temporarily unavailable.", 503)

    async def action(request):
        if not _exact_https_host(request.scope, host):
            return _plain("Not found.", 404)
        session = sessions.get(request)
        if not session:
            return _plain("Independent human login required.", 401)
        if (request.headers.getlist("origin") != [console_origin]
                or request.headers.get("sec-fetch-site") not in (None, "same-origin")):
            return _plain("Origin rejected.", 403)
        try:
            data = await _form(request)
            csrf, verb = data.pop("csrf", ""), data.pop("action", "")
            if not sessions.consume_form(session, csrf):
                return _plain("Consent form rejected.", 403)
            fields = {
                "takeover": {"session_id", "confirm"},
                "continue": {"session_id", "lease_id"},
                "frame": {"session_id", "lease_id"},
                "click": {"session_id", "lease_id", "x", "y"},
                "text": {"session_id", "lease_id", "value"},
                "key": {"session_id", "lease_id", "value"},
                "save": {"session_id", "lease_id", "origin", "confirm"},
                "release": {"session_id", "lease_id", "confirm"},
                "restore": {"profile_id", "origin", "confirm"},
                "revoke": {"profile_id", "confirm"},
            }
            if verb not in fields or set(data) != fields[verb]:
                raise ValueError("Invalid action.")
            if "confirm" in data and data["confirm"] != "yes":
                raise ValueError("Explicit consent required.")
            if "origin" in data and data["origin"] != demo_origin:
                raise ValueError("Demo origin mismatch.")
            ctx = session.ctx
            sid, lease = data.get("session_id"), data.get("lease_id")
            frame = None
            notice = "Action completed."

            def login_deadline(*, active=False):
                return sessions.live_until(session, active=active)

            if verb == "takeover":
                await runtime.begin_manual(ctx, sid, login_deadline=login_deadline)
            elif verb == "continue":
                await runtime.continue_manual(ctx, sid, lease, login_deadline)
                notice = "Manual control continued."
            elif verb == "frame":
                frame = await runtime.human_frame(ctx, sid, lease)
            elif verb in ("click", "text", "key"):
                value = (int(data["x"]), int(data["y"])) if verb == "click" else data["value"]
                await runtime.human_input(ctx, sid, lease, verb, value,
                                          login_deadline=login_deadline)
            elif verb == "save":
                await runtime.human_save(ctx, sid, lease, demo_origin, store)
                notice = "Encrypted test profile saved."
            elif verb == "release":
                result = await runtime.end_manual(ctx, sid, lease)
                notice = "Browser closed." if result["closed"] else "Cleanup pending."
            elif verb == "restore":
                await runtime.human_restore(ctx, data["profile_id"], demo_origin, store,
                                            login_deadline=login_deadline)
                notice = "Test profile restored into private manual control."
            elif verb == "revoke":
                if not await asyncio.to_thread(store.revoke, ctx, _resource(data["profile_id"])):
                    raise ValueError("Profile unavailable.")
                notice = "Saved test profile revoked."
            return await render(session, notice=notice, frame=frame)
        except Exception:
            # Never reflect submitted text, browser state, identifiers from
            # rejected requests, storage exceptions or authentication material.
            return _plain("Sandbox action unavailable or rejected.", 400)

    routes = [Route("/human", page, methods=["GET"]),
              Route("/human/action", action, methods=["POST"])]
    if workspace is not None:
        from workspace_http import create_workspace_routes
        routes.extend(create_workspace_routes(workspace, sessions, console_origin))
    return Starlette(routes=routes)


def compose_sandbox_apps(mcp_app, human_app, *, mcp_origin, human_origin):
    """Explicit host separation, sharing the MCP runtime's ASGI lifespan."""
    if (_origin(mcp_origin) != mcp_origin or _origin(human_origin) != human_origin
            or mcp_origin == human_origin):
        raise ValueError("Separate exact HTTPS origins required.")
    mcp_host, human_host = urlsplit(mcp_origin).netloc, urlsplit(human_origin).netloc

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            return await mcp_app(scope, receive, send)
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        if _exact_https_host(scope, human_host):
            return await human_app(scope, receive, send)
        if _exact_https_host(scope, mcp_host):
            return await mcp_app(scope, receive, send)
        return await _plain("Not found.", 404)(scope, receive, send)

    return app
