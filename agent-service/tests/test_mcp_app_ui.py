"""Contract tests for Nanou Browser MCP Apps visual control resource.

An attached session is hydrated with read-only status and screenshot calls.
Existing browser and credential policies remain enforced by the server tools;
mutating actions still require explicit user controls.
"""
import asyncio
import server


def test_mcp_app_resource_and_tool_metadata():
    # FastMCP's HTTP session manager has a single-use lifecycle. Inspect the
    # registered resources directly here; test_security exercises the complete
    # authenticated HTTP handshake, tool discovery and resource read together.
    async def verify():
        tools = await server.mcp.list_tools()
        tool = next(t for t in tools if t.name == "browser_open_ui")
        meta = tool.model_dump(by_alias=True).get("_meta") or {}
        assert meta.get("ui", {}).get("resourceUri") == server.MCP_APP_URI
        assert meta.get("openai/outputTemplate") == server.MCP_APP_URI

        resources = await server.mcp.list_resources()
        assert any(str(r.uri) == server.MCP_APP_URI for r in resources)
        data = list(await server.mcp.read_resource(server.MCP_APP_URI))
        assert len(data) == 1
        assert data[0].mime_type == "text/html;profile=mcp-app"
        html = data[0].content
        assert "ui/initialize" in html
        assert "ui/notifications/initialized" in html
        assert '"tools/call"' in html
        assert "browser_session_create" in html
        assert "browser_form_controls" in html
        assert "browser_screenshot" in html
        assert "window.parent.postMessage" in html

    asyncio.run(verify())


def test_view_is_self_contained_and_does_not_store_credentials():
    html = server.browser_control_html()
    assert html.lower().startswith("<!doctype html>")
    assert "localStorage" not in html
    assert "sessionStorage" not in html
    assert "<script src=" not in html
    assert "window.parent" in html
    # Do not put credentials or bearer tokens in query strings, storage,
    # or the iframe, and never evaluate HTML received from a third-party site.
    assert ".innerHTML" not in html
    assert "NANOU_AGENT_API_KEY" not in html
    assert "NANOU_LLM_API_KEY" not in html


def test_open_ui_bootstrap_can_be_called_without_browser_or_secrets():
    result = asyncio.run(server.browser_open_ui())
    assert result == {
        "status": "ready",
        "ui_resource": server.MCP_APP_URI,
        "hint": "Use the controls to create a Chromium session, inspect and fill a public web page.",
    }
