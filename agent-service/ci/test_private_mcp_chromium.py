"""Actual private MCP transport and Chromium; fixed synthetic origin fixture only.

The URL/DNS guard remains in the execution path. Only a successful request
to the fixture origin is intercepted and fulfilled, never sent to a third party.
No user credentials, real forms, production data, or external writes.
"""
import json
import os
from base64 import b64decode
from profile_vault import LocalProfileVault
from urllib.parse import urlsplit

from starlette.testclient import TestClient
import server

ORIGIN = "https://example.org"
KEY = "x" * 43
OWNER = "synthetic-ci-admin-only"
HTML = """<!doctype html><title>Nanou private QA</title>
<body><h1>Nanou private QA</h1><label for="demo">Demo field</label>
<input id="demo"><button id="demo-button" type="button"
onclick="document.querySelector('#status').textContent='Clicked successfully'">
Demo button</button><p id="status">Ready</p>
<button id="remember" type="button" onclick="document.cookie='demo_profile=synthetic; Secure; SameSite=Lax; Path=/'; localStorage.setItem('demo_profile','synthetic');document.querySelector('#profile').textContent='Demo profile active'">Remember demo</button>
<p id="profile">No demo profile</p><script>if(document.cookie.includes('demo_profile=synthetic') && localStorage.getItem('demo_profile')==='synthetic')document.querySelector('#profile').textContent='Demo profile active';</script></body>"""


class FixtureContinuation:
    def __init__(self, route):
        self.route = route
        self.request = route.request

    async def continue_(self):
        if urlsplit(self.request.url).hostname == "example.org":
            await self.route.fulfill(status=200, content_type="text/html", body=HTML)
        else:
            await self.route.abort("blockedbyclient")

    async def abort(self, reason):
        await self.route.abort(reason)


class FixturePool(server.BrowserPool):
    async def _guard_route(self, route):
        await super()._guard_route(FixtureContinuation(route))

    async def _profile_fetch_once(self, route):
        # Only substitute the network fetch boundary. The production exact
        # origin and public-host checks remain in the restored-context path.
        await FixtureContinuation(route).continue_()


def parse(response):
    assert response.status_code == 200, response.status_code
    if response.headers.get("content-type", "").startswith("text/event-stream"):
        events = [json.loads(line[6:]) for line in response.text.splitlines()
                  if line.startswith("data: ")]
        assert events
        return events[-1]
    return response.json()


def test_private_mcp_chromium_real_tab_and_form_flow(monkeypatch, tmp_path):
    monkeypatch.setenv("NANOU_AGENT_API_KEY", OWNER)
    monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN_ENABLED", "true")
    monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN", KEY)
    monkeypatch.delenv("NANOU_BROWSER_CDP_URL", raising=False)
    monkeypatch.delenv("NANOU_DATABASE_URL", raising=False)
    monkeypatch.delenv("NANOU_PRIVATE_WORKSPACE_ENABLED", raising=False)
    monkeypatch.setattr(server, "configured_oauth", lambda: None)
    monkeypatch.setattr(server, "MAX_SESSIONS", 1)
    monkeypatch.setattr(server, "LOW_MEMORY_MODE", True)
    pool = FixturePool()
    monkeypatch.setattr(server, "pool", pool)
    headers = {"Authorization": "Bearer " + KEY,
               "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": "2025-03-26"}
    counter = 0

    with TestClient(server.app, base_url="https://private-browser.example.org") as c:
        def rpc(method, params=None):
            nonlocal counter
            counter += 1
            r = c.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": counter, "method": method, "params": params or {},
            })
            msg = parse(r)
            assert msg.get("id") == counter and "error" not in msg, msg
            return r, msg["result"]

        def call(name, **arguments):
            _, data = rpc("tools/call", {"name": name, "arguments": arguments})
            assert not data.get("isError"), data
            if "structuredContent" in data:
                value = data["structuredContent"]
                assert "error" not in value, value
                return value
            content = data.get("content", [])
            if content and content[0].get("type") == "text":
                value = json.loads(content[0]["text"])
                assert "error" not in value, value
                return value
            return content

        try:
            assert c.get("/healthz").status_code == 200
            assert c.post("/mcp", json={}).status_code == 401
            assert c.post("/api/credentials/authorize", headers=headers, json={}).status_code == 401
            initial, result = rpc("initialize", {
                "protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "private-ci", "version": "1"},
            })
            session_header = initial.headers.get("mcp-session-id")
            if session_header:
                headers["Mcp-Session-Id"] = session_header
            headers["MCP-Protocol-Version"] = result["protocolVersion"]
            r = c.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "method": "notifications/initialized",
            })
            assert r.status_code == 202
            _, listed = rpc("tools/list")
            names = {t["name"] for t in listed["tools"]}
            assert len(names) == 54
            assert {"file_text_stats", "file_diff", "file_csv_profile", "file_json_profile"} <= names
            assert {"github_ci_status", "github_ci_runs", "github_ci_run",
                    "github_ci_jobs", "github_ci_artifacts"} <= names
            monkeypatch.delenv("NANOU_GITHUB_CI_READ_ENABLED", raising=False)
            assert call("github_ci_status")["status"] == "disabled"
            _, ci_disabled = rpc("tools/call", {"name": "github_ci_runs", "arguments": {}})
            assert "error" in ci_disabled["structuredContent"]
            assert "worker_execute_reviewed_python" in names
            assert {"file_append", "file_replace", "file_read_lines"} <= names
            assert "worker_execution_status" in names
            monkeypatch.delenv("NANOU_PRIVATE_WORKER_ENABLED", raising=False)
            assert call("worker_execution_status") == {"status": "disabled", "execution_available": False}
            _, worker_disabled = rpc("tools/call", {"name": "worker_execute_reviewed_python", "arguments": {"source": "print(1)"}})
            assert "error" in worker_disabled["structuredContent"]
            import private_worker_bridge as bridge
            from private_worker_gateway import Settings, dispatch
            from hashlib import sha256
            source = "print(7)"
            synthetic_worker_key = "z" * 43
            settings = Settings(synthetic_worker_key, "sha256:"+"a"*64,
                                frozenset({sha256(source.encode()).hexdigest()}))
            result = {"status":"completed", "output":"7\n", "exit_code":0, "cleanup_verified":True}
            monkeypatch.setenv("NANOU_PRIVATE_WORKER_ENABLED", "true")
            monkeypatch.setenv("NANOU_PRIVATE_WORKER_ENDPOINT", "https://worker.example.org/v1/execute")
            monkeypatch.setenv("NANOU_PRIVATE_WORKER_AUTH_TOKEN", synthetic_worker_key)
            monkeypatch.setattr(bridge, "_post", lambda url, token, payload:
                                dispatch(settings, "Bearer "+token, json.dumps(payload).encode(),
                                         lambda *args: result))
            assert call("worker_execute_reviewed_python", source=source) == result
            _, worker_denied = rpc("tools/call", {"name":"worker_execute_reviewed_python",
                                                  "arguments":{"source":"print(8)"}})
            assert "error" in worker_denied["structuredContent"]
            monkeypatch.delenv("NANOU_PRIVATE_WORKER_ENABLED")
            assert {"file_list", "file_info", "file_read", "file_create", "file_write",
                    "file_copy", "file_move", "file_search"} <= names
            assert {"browser_tab_create", "browser_tab_switch", "browser_open_ui",
                    "browser_find_text", "browser_resize_viewport"} <= names
            opened = call("browser_session_create", url=ORIGIN + "/")
            sid = opened["session_id"]
            for name, arguments in (("browser_session_create", {"url": ORIGIN + "/"}),
                                    ("browser_fetch", {"url": ORIGIN + "/"})):
                _, refused = rpc("tools/call", {"name": name, "arguments": arguments})
                assert "Low-memory profile" in refused["structuredContent"]["error"]
            assert opened["title"] == "Nanou private QA"
            resumed = call("browser_open_ui")
            assert resumed["session_id"] == sid and resumed["status"] == "connected"
            assert call("browser_session_status", session_id=sid)["closed"] is False
            assert call("browser_tabs_list", session_id=sid)["tabs"][0]["url"] == ORIGIN + "/"
            assert "Nanou private QA" in call("browser_snapshot", session_id=sid)["text"]
            assert call("browser_fill", session_id=sid, target="css:#demo",
                        value="synthetic value")["filled"]
            call("browser_click", session_id=sid, target="css:#demo-button")
            assert "Clicked successfully" in call("browser_snapshot", session_id=sid)["text"]
            # Independent MCP client handshake with the same private credential.
            # Browser context lives in the server pool, not the transport ID.
            old_transport = headers.pop("Mcp-Session-Id", None)
            initial, fresh = rpc("initialize", {
                "protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "private-ci-reconnect", "version": "1"},
            })
            new_transport = initial.headers.get("mcp-session-id")
            assert old_transport and new_transport and old_transport != new_transport
            headers["Mcp-Session-Id"] = new_transport
            headers["MCP-Protocol-Version"] = fresh["protocolVersion"]
            assert c.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "method": "notifications/initialized",
            }).status_code == 202
            assert call("browser_session_status")["session_id"] == sid
            assert "Clicked successfully" in call("browser_snapshot", session_id=sid)["text"]
            assert c.post("/mcp", headers={k:v for k,v in headers.items() if k!="Authorization"},
                          json={}).status_code == 401
            first = call("browser_tabs_list", session_id=sid)["tabs"][0]["tab_id"]
            second = call("browser_tab_create", session_id=sid, url=ORIGIN + "/second")["tab_id"]
            assert len(call("browser_tabs_list", session_id=sid)["tabs"]) == 2
            assert call("browser_find_text", session_id=sid, query="Nanou private QA")["matches"] >= 1
            call("browser_tab_switch", session_id=sid, tab_id=first)
            assert call("browser_resize_viewport", session_id=sid, width=800, height=600)["width"] == 800
            assert call("browser_reload", session_id=sid)["navigation"] == "fresh_get"
            image = call("browser_screenshot", session_id=sid)
            assert any(item.get("type") == "image" and
                       b64decode(item["data"]).startswith(b"\x89PNG\r\n\x1a\n") for item in image)
            assert call("browser_tab_close", session_id=sid, tab_id=second)["closed"]
            # Actual Chromium capture/restore through owner-only HTTP; use the
            # existing encrypted local profile vault for this synthetic fixture.
            private_dir = tmp_path / "profile-qa"
            private_dir.mkdir(mode=0o700)
            vault = LocalProfileVault((private_dir / "profile.sqlite3").resolve(), os.urandom(32), "qa")
            class FixtureProfileStore:
                origin = ORIGIN
                def invoke(self, operation, args):
                    if operation == "status":
                        rows = vault.list_metadata("qa-owner")
                        return {"profile": rows[0] if rows else None}
                    if operation == "save":
                        assert args["expected_profile_id"] is None
                        return {"profile": vault.save_approved("qa-owner", ORIGIN, args["state"], args["ttl_seconds"])}
                    if operation == "load":
                        return vault.load_approved("qa-owner", args["profile_id"], ORIGIN)
                    if operation == "revoke":
                        return {"revoked": vault.revoke("qa-owner", args["profile_id"])}
                    raise ValueError("Unexpected operation")
            monkeypatch.setattr(server.PostgresProfileStore, "from_environment", lambda: FixtureProfileStore())
            owner_headers = {"Authorization": "Bearer " + OWNER}
            call("browser_click", session_id=sid, target="css:#remember")
            assert "Demo profile active" in call("browser_snapshot", session_id=sid)["text"]
            assert c.post("/api/profile/save", headers=headers, json={}).status_code == 401
            saved = c.post("/api/profile/save", headers=owner_headers,
                           json={"session_id": sid, "expected_profile_id": None, "ttl_seconds": 3600})
            assert saved.status_code == 200, saved.status_code
            profile_id = saved.json()["profile"]["profile_id"]
            assert "synthetic" not in saved.text
            assert c.post("/api/profile/restore", headers=headers, json={"profile_id": profile_id}).status_code == 401
            # A restore must not evict the current browser context.
            assert c.post("/api/profile/restore", headers=owner_headers, json={"profile_id": profile_id}).status_code == 409
            assert call("browser_session_close", session_id=sid)["closed"]
            restored = c.post("/api/profile/restore", headers=owner_headers, json={"profile_id": profile_id})
            assert restored.status_code == 200, restored.status_code
            fresh_id = restored.json()["session_id"]
            assert fresh_id != sid
            assert "Demo profile active" in call("browser_snapshot", session_id=fresh_id)["text"]
            assert call("browser_session_close", session_id=fresh_id)["closed"]
            assert c.post("/api/profile/revoke", headers=owner_headers, json={"profile_id": profile_id}).json() == {"revoked": True}
            # Disabled tools remain visible but cannot access files.
            _, disabled = rpc("tools/call", {"name": "file_list", "arguments": {}})
            assert "error" in disabled["structuredContent"]
            monkeypatch.setenv("NANOU_PRIVATE_WORKSPACE_ENABLED", "true")
            assert call("file_list")["files"] == []
            first = call("file_create", path="notes/demo.md", text="Synthetic browser evidence")
            changed = call("file_write", path="notes/demo.md", revision=first["revision"],
                           text="Verified synthetic browser evidence")
            assert call("file_read", path="notes/demo.md", offset=0)["text"] == "Verified synthetic browser evidence"
            copied = call("file_copy", path="notes/demo.md", revision=changed["revision"],
                          destination="notes/copy.md")
            moved = call("file_move", path="notes/copy.md", revision=copied["revision"],
                         destination="archive/copy.md")
            assert moved["sha256"] == changed["sha256"]
            assert len(call("file_search", query="synthetic")["matches"]) == 2
            assert call("file_info", path="notes/demo.md") == changed
            _, stale = rpc("tools/call", {"name": "file_write", "arguments":
                           {"path": "notes/demo.md", "revision": first["revision"], "text": "denied"}})
            assert "error" in stale["structuredContent"]
            appended = call("file_append", path="notes/demo.md", revision=changed["revision"], text="\nExtra line")
            edited = call("file_replace", path="notes/demo.md", revision=appended["revision"], old="Extra line", new="Updated")
            line = call("file_read_lines", path="notes/demo.md", start_line=2, count=1)
            assert line["text"] == "Updated" and line["revision"] == edited["revision"]
            assert call("file_text_stats", path="notes/demo.md")["lines"] == 2
            difference = call("file_diff", path="archive/copy.md", other_path="notes/demo.md")
            assert not difference["identical"] and not difference["truncated"]
            call("file_create", path="report.csv", text="A,B\n1,")
            assert call("file_csv_profile", path="report.csv")["empty_cells"] == 1
            call("file_create", path="report.json", text='{"ok":true,"values":[1,null]}')
            assert call("file_json_profile", path="report.json")["types"]["boolean"] == 1
            # Deliberately close only our own synthetic Chromium instance while
            # its handle still occupies the low-memory registry. A fresh create
            # must recover capacity without replaying any action or old state.
            lost = call("browser_session_create", url=ORIGIN+"/")["session_id"]
            server.credential_approvals.approve(lost, "DEMO")
            c.portal.call(pool._browser.close)
            assert lost in pool._sessions
            recovered = call("browser_session_create", url=ORIGIN+"/")["session_id"]
            assert recovered != lost and lost not in pool._sessions
            assert call("browser_session_status", session_id=lost)["status"] == "no_active_session"
            assert not server.credential_approvals.consume(lost, "DEMO")
            assert "Nanou private QA" in call("browser_snapshot", session_id=recovered)["text"]
            assert call("browser_session_close", session_id=recovered)["closed"]
            # Existing session id cannot circumvent token revocation.
            monkeypatch.setenv("NANOU_PRIVATE_MCP_TOKEN_ENABLED", "false")
            assert c.post("/mcp", headers=headers, json={}).status_code == 401
        finally:
            c.portal.call(pool.close_all)
    assert not pool._sessions and pool._browser is None
