"""Contract tests for Nanou Browser MCP Apps visual control resource.

The view is passive until the user clicks a control; existing browser and
credential policies remain enforced by the server tools.
"""
import asyncio
import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
import server


def test_mcp_app_resource_and_tool_metadata(monkeypatch):
    monkeypatch.setenv("NANOU_AGENT_API_KEY", "test-only-token")

    async def verify():
        async with server.mcp_app.router.lifespan_context(server.mcp_app):
            transport = httpx.ASGITransport(app=server.app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                headers={"Authorization": "Bearer test-only-token"},
                timeout=httpx.Timeout(15.0, read=30.0),
            ) as http_client:
                async with streamable_http_client(
                    "http://testserver/mcp",
                    http_client=http_client,
                    terminate_on_close=True,
                ) as (reader, writer, _get_session):
                    async with ClientSession(reader, writer) as client:
                        await client.initialize()
                        listed = await client.list_tools()
                        tool = next(t for t in listed.tools if t.name == "browser_open_ui")
                        meta = tool.model_dump(by_alias=True).get("_meta") or {}
                        assert meta.get("ui", {}).get("resourceUri") == server.MCP_APP_URI
                        assert meta.get("openai/outputTemplate") == server.MCP_APP_URI

                        resources = await client.list_resources()
                        assert any(str(r.uri) == server.MCP_APP_URI for r in resources.resources)
                        data = await client.read_resource(server.MCP_APP_URI)
                        assert len(data.contents) == 1
                        content = data.contents[0].model_dump(by_alias=True)
                        assert content.get("mimeType") == "text/html;profile=mcp-app"
                        html = content.get("text", "")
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
