"""Contract tests for Nanou Browser MCP Apps visual control resource.

The view is passive until the user clicks a control; existing browser and
credential policies remain enforced by the server tools.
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


# Deployed OAuth Interactive Preview surface at 8ebc3535.
PREVIEW_PARAMETERS = {
    "browser_open_ui": [
        "session_id"
    ],
    "browser_search": [
        "query",
        "max_results",
        "recency",
        "category"
    ],
    "browser_fetch": [
        "url",
        "max_chars"
    ],
    "browser_fetch_many": [
        "urls",
        "max_chars"
    ],
    "browser_session_create": [
        "url"
    ],
    "browser_session_status": [
        "session_id"
    ],
    "browser_navigate": [
        "session_id",
        "url"
    ],
    "browser_snapshot": [
        "session_id"
    ],
    "browser_click": [
        "session_id",
        "target"
    ],
    "browser_fill": [
        "session_id",
        "target",
        "value"
    ],
    "browser_press": [
        "session_id",
        "target",
        "key"
    ],
    "browser_wait": [
        "session_id",
        "seconds"
    ],
    "browser_back": [
        "session_id"
    ],
    "browser_form_controls": [
        "session_id"
    ],
    "browser_select": [
        "session_id",
        "target",
        "option"
    ],
    "browser_check": [
        "session_id",
        "target",
        "checked"
    ],
    "browser_scroll": [
        "session_id",
        "direction",
        "pixels"
    ],
    "browser_screenshot": [
        "session_id"
    ],
    "browser_session_close": [
        "session_id"
    ],
    "browser_credential_status": [],
    "browser_fill_saved_login": [
        "session_id",
        "credential_id"
    ],
    "browser_run_task": [
        "goal",
        "start_url",
        "max_steps"
    ],
    "browser_start_task": [
        "goal",
        "start_url",
        "session_id",
        "max_steps"
    ],
    "browser_task_status": [
        "run_id"
    ],
    "browser_task_cancel": [
        "run_id"
    ]
}
PREVIEW_REQUIRED = {
    "browser_open_ui": [],
    "browser_search": [
        "query"
    ],
    "browser_fetch": [
        "url"
    ],
    "browser_fetch_many": [
        "urls"
    ],
    "browser_session_create": [
        "url"
    ],
    "browser_session_status": [
        "session_id"
    ],
    "browser_navigate": [
        "session_id",
        "url"
    ],
    "browser_snapshot": [
        "session_id"
    ],
    "browser_click": [
        "session_id",
        "target"
    ],
    "browser_fill": [
        "session_id",
        "target",
        "value"
    ],
    "browser_press": [
        "session_id",
        "target",
        "key"
    ],
    "browser_wait": [
        "session_id"
    ],
    "browser_back": [
        "session_id"
    ],
    "browser_form_controls": [
        "session_id"
    ],
    "browser_select": [
        "session_id",
        "target",
        "option"
    ],
    "browser_check": [
        "session_id",
        "target"
    ],
    "browser_scroll": [
        "session_id"
    ],
    "browser_screenshot": [
        "session_id"
    ],
    "browser_session_close": [
        "session_id"
    ],
    "browser_credential_status": [],
    "browser_fill_saved_login": [
        "session_id",
        "credential_id"
    ],
    "browser_run_task": [
        "goal",
        "start_url"
    ],
    "browser_start_task": [
        "goal"
    ],
    "browser_task_status": [
        "run_id"
    ],
    "browser_task_cancel": [
        "run_id"
    ]
}

def test_existing_preview_tool_contract():
    async def verify():
        tools = {t.name: t for t in await server.mcp.list_tools()}
        assert len(tools) == 54
        assert {"file_text_stats", "file_diff", "file_csv_profile", "file_json_profile"} <= set(tools)
        assert set(PREVIEW_PARAMETERS) <= set(tools)
        for name, parameters in PREVIEW_PARAMETERS.items():
            schema = tools[name].model_dump(by_alias=True)["inputSchema"]
            assert set(parameters) <= set(schema.get("properties", {}))
            assert set(schema.get("required", [])) <= set(PREVIEW_REQUIRED[name])
    asyncio.run(verify())
