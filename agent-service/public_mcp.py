"""Opt-in stateless public sandbox MCP application factory.

Never mount this in the existing owner app. No default app or auto-deploy.
The caller supplies the separate trusted issuer and dedicated sandbox ledger.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP, Image
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

from public_oauth import PublicOAuthVerifier
from public_runtime import PRINCIPAL, PublicSandboxRuntime
from tenant_policy import SandboxTenantGate


class PublicMcpGuard:
    def __init__(self, inner, verifier: PublicOAuthVerifier):
        self.inner = inner
        self.verifier = verifier

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self.inner(scope, receive, send)
            return
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        path = scope.get("path")
        method = scope.get("method")
        headers = scope.get("headers", [])
        config = self.verifier.settings
        auth = [v for k, v in headers if k.lower() == b"authorization"]
        if method in {"GET", "HEAD"} and path == "/healthz":
            # Process liveness only. No database, identity, quota or browser activity.
            response = JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})
        elif method in {"GET", "HEAD"} and path in {
            "/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"
        }:
            response = JSONResponse(config.metadata(), headers={"Cache-Control": "no-store"})
        elif path != "/mcp":
            response = JSONResponse({"error": "Not found."}, status_code=404)
        elif method != "POST":
            response = JSONResponse({"error": "Stateless MCP requires POST."}, status_code=405,
                                    headers={"Allow": "POST"})
        elif any(k.lower() == b"mcp-session-id" for k, _ in headers):
            response = JSONResponse({"error": "Stateful MCP session identifiers are not accepted."},
                                    status_code=400)
        else:
            token = auth[0].decode("latin-1") if len(auth) == 1 else ""
            try:
                principal = await self.verifier.authenticate(token[7:]) if token.startswith("Bearer ") else None
            except Exception:
                principal = None
            if principal is not None:
                reset = PRINCIPAL.set(principal)
                try:
                    await self.inner(scope, receive, send)
                finally:
                    PRINCIPAL.reset(reset)
                return
            response = JSONResponse({"error": "Unauthorized."}, status_code=401,
                                    headers={"WWW-Authenticate": config.challenge(),
                                             "Cache-Control": "no-store"})
        await response(scope, receive, send)


def create_public_mcp_app(verifier: PublicOAuthVerifier, gate: SandboxTenantGate,
                          pool_factory, *, owner_settings=None, max_accounts=2,
                          idle_seconds=1800, workspace=None, jobs=None, artifacts=None, connectors=False, cloud=None, generalist=False):
    if not isinstance(verifier, PublicOAuthVerifier) or not isinstance(gate, SandboxTenantGate):
        raise TypeError("Dedicated public sandbox verifier and ledger are required.")
    verifier.settings.require_separate_from_owner(owner_settings)
    if workspace is not None:
        from public_workspace import SandboxWorkspace
        if not isinstance(workspace, SandboxWorkspace) or workspace.ledger is not gate.ledger:
            raise ValueError("Dedicated sandbox workspace required.")
    if jobs is not None:
        from public_jobs import StaticJobManager
        if not isinstance(jobs, StaticJobManager) or jobs.workspace is not workspace:
            raise ValueError("Jobs must use the same explicit synthetic workspace.")
    if artifacts is not None:
        from public_artifacts import NativeArtifactEngine
        if not isinstance(artifacts, NativeArtifactEngine) or artifacts.workspace is not workspace:
            raise ValueError("Artifacts must use the same explicit synthetic workspace.")
    if cloud is not None:
        from cloud_client import CloudSandboxClient
        if not isinstance(cloud, CloudSandboxClient):
            raise ValueError("Dedicated cloud sandbox client required.")
    runtime = PublicSandboxRuntime(gate, pool_factory, max_accounts=max_accounts,
                                   idle_seconds=idle_seconds)

    if type(connectors) is not bool:
        raise ValueError("Connector registry requires explicit boolean opt-in.")
    registry = None
    if connectors:
        from public_connectors import LocalConnectorRegistry
        registry = LocalConnectorRegistry(runtime, workspace=workspace, jobs=jobs)

    if type(generalist) is not bool:
        raise ValueError("Generalist mission engine requires explicit boolean opt-in.")
    missions = None
    if generalist:
        from generalist_missions import MissionEngine
        missions = MissionEngine(runtime, workspace=workspace, jobs=jobs, artifacts=artifacts, cloud=cloud)

    p = urlsplit(verifier.settings.resource)
    mcp = FastMCP(
        "Nanou Browser Public Sandbox",
        stateless_http=True, json_response=True, max_request_body_size=65536,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[p.netloc, p.hostname, p.hostname + ":443"],
            allowed_origins=[f"{p.scheme}://{p.netloc}"],
        ),
        instructions=("Restricted sandbox browser. Do not enter credentials, payments or private data. "
                      + ("For any authorized project, discover available capabilities with mission_capabilities, "
                         "inspect using direct read tools, and construct explicit dependent steps with evidence checks. "
                         "Continue independent steps when a dependency fails; do not replay uncertain actions. "
                         if missions is not None else "")),
    )

    @mcp.tool()
    async def browser_session_create(url: str) -> dict:
        """Create a sandbox session. To resume, call browser_session_status without an ID first."""
        return await runtime.invoke("browser_session_create", {"url": url})

    @mcp.tool()
    async def browser_session_status(session_id: str = "") -> dict:
        """Inspect your own session. Omit the ID to recover only your live session handle."""
        return await runtime.invoke("browser_session_status", {"session_id": session_id})

    @mcp.tool()
    async def browser_navigate(session_id: str, url: str) -> dict:
        """Navigate your session to an approved public test origin."""
        return await runtime.invoke("browser_navigate", {"session_id": session_id, "url": url})

    @mcp.tool()
    async def browser_snapshot(session_id: str) -> dict:
        """Inspect visible test page text and controls."""
        return await runtime.invoke("browser_snapshot", {"session_id": session_id})

    @mcp.tool()
    async def browser_form_controls(session_id: str) -> dict:
        """Read form control metadata, not values."""
        return await runtime.invoke("browser_form_controls", {"session_id": session_id})

    @mcp.tool()
    async def browser_scroll(session_id: str, direction: str = "down", pixels: int = 600) -> dict:
        """Scroll within your session using bounded viewport movement."""
        return await runtime.invoke("browser_scroll", {"session_id": session_id,
                                                        "direction": direction, "pixels": pixels})

    @mcp.tool()
    async def browser_screenshot(session_id: str):
        """Capture a bounded PNG from your own public test session."""
        result = await runtime.invoke("browser_screenshot", {"session_id": session_id})
        return Image(data=result, format="png") if isinstance(result, bytes) else result

    @mcp.tool()
    async def browser_session_close(session_id: str) -> dict:
        """Close your own sandbox browser, even after quota exhaustion."""
        return await runtime.invoke("browser_session_close", {"session_id": session_id})

    if workspace is not None:
        # Only explicitly composed sandbox apps register these tools. Identity
        # comes from the verified request ContextVar, not a tool argument.
        @mcp.tool()
        async def file_list() -> dict:
            """List files in your human-approved synthetic virtual workspace."""
            return await asyncio.to_thread(workspace.invoke, "file_list", {})

        @mcp.tool()
        async def file_info(path: str) -> dict:
            """Read metadata and revision for a virtual file."""
            return await asyncio.to_thread(workspace.invoke, "file_info", {"path": path})

        @mcp.tool()
        async def file_read(path: str, offset: int = 0) -> dict:
            """Read up to 8000 characters of an approved UTF-8 virtual file."""
            return await asyncio.to_thread(workspace.invoke, "file_read", {"path": path, "offset": offset})

        @mcp.tool()
        async def file_create(path: str, text: str) -> dict:
            """Create a new UTF-8 file; never overwrite an existing destination."""
            return await asyncio.to_thread(workspace.invoke, "file_create", {"path": path, "text": text})

        @mcp.tool()
        async def file_write(path: str, revision: str, text: str) -> dict:
            """Replace approved synthetic text with an exact current revision (16 KiB limit)."""
            return await asyncio.to_thread(workspace.invoke, "file_write", {"path": path, "revision": revision, "text": text})

        @mcp.tool()
        async def file_copy(path: str, revision: str, destination: str) -> dict:
            """Copy approved text to a new relative path without overwriting."""
            return await asyncio.to_thread(workspace.invoke, "file_copy", {"path": path, "revision": revision, "destination": destination})

        @mcp.tool()
        async def file_move(path: str, revision: str, destination: str) -> dict:
            """Move an approved virtual text file to a new path with revision checking."""
            return await asyncio.to_thread(workspace.invoke, "file_move", {"path": path, "revision": revision, "destination": destination})

        @mcp.tool()
        async def file_search(query: str) -> dict:
            """Search approved virtual text files for a literal string."""
            return await asyncio.to_thread(workspace.invoke, "file_search", {"query": query})

    if jobs is not None:
        @mcp.tool()
        async def agent_plan(files: list[dict[str, str]], request_id: str) -> dict:
            """Plan 1-8 static checks of exact synthetic file revisions, using a UUID request ID. No code execution."""
            return await asyncio.to_thread(jobs.invoke, "agent_plan", {"files": files, "request_id": request_id})

        @mcp.tool()
        async def agent_resume(job_id: str) -> dict:
            """Start or resume an existing static-check plan before its authorization expires."""
            return await asyncio.to_thread(jobs.invoke, "agent_resume", {"job_id": job_id})

        @mcp.tool()
        async def agent_pause(job_id: str) -> dict:
            """Pause after the current atomic static check; preserve its checkpoint."""
            return await asyncio.to_thread(jobs.invoke, "agent_pause", {"job_id": job_id})

        @mcp.tool()
        async def agent_cancel(job_id: str) -> dict:
            """Cancel your own static-check job without consuming credits."""
            return await asyncio.to_thread(jobs.invoke, "agent_cancel", {"job_id": job_id})

        @mcp.tool()
        async def agent_progress(job_id: str) -> dict:
            """Inspect your own job status, deadline and committed step count."""
            return await asyncio.to_thread(jobs.invoke, "agent_progress", {"job_id": job_id})

        @mcp.tool()
        async def agent_history() -> dict:
            """List your own bounded static-check job history."""
            return await asyncio.to_thread(jobs.invoke, "agent_history", {})

        @mcp.tool()
        async def agent_checkpoint(job_id: str) -> dict:
            """Read static diagnostics and file revisions under the original human grant; never raw source."""
            return await asyncio.to_thread(jobs.invoke, "agent_checkpoint", {"job_id": job_id})

        @mcp.tool()
        async def artifact_export(job_id: str, path: str) -> dict:
            """Save an approved static-check report as a new Markdown or JSON virtual file."""
            return await asyncio.to_thread(jobs.invoke, "artifact_export", {"job_id": job_id, "path": path})

    if artifacts is not None:
        @mcp.tool()
        async def document_create(path: str, title: str, paragraphs: list[str]) -> dict:
            """Generate a bounded synthetic Word document in an independently approved workspace."""
            return await asyncio.to_thread(artifacts.invoke, "document_create", {"path": path, "title": title, "paragraphs": paragraphs})

        @mcp.tool()
        async def spreadsheet_create(path: str, title: str, headers: list[str], rows: list[list[str | int | float | bool | None]]) -> dict:
            """Generate a bounded Excel table of literal values, without formulas or macros."""
            return await asyncio.to_thread(artifacts.invoke, "spreadsheet_create", {"path": path, "title": title, "headers": headers, "rows": rows})

        @mcp.tool()
        async def presentation_create(path: str, title: str, slides: list[dict]) -> dict:
            """Generate a bounded PowerPoint with slide titles and bullet lists."""
            return await asyncio.to_thread(artifacts.invoke, "presentation_create", {"path": path, "title": title, "slides": slides})

        @mcp.tool()
        async def pdf_create(path: str, title: str, paragraphs: list[str]) -> dict:
            """Generate a bounded plain-text PDF with supported Latin glyphs."""
            return await asyncio.to_thread(artifacts.invoke, "pdf_create", {"path": path, "title": title, "paragraphs": paragraphs})

    if registry is not None:
        @mcp.tool()
        async def connector_list() -> dict:
            """List registered local read-only sandbox modules; no external MCP connections."""
            return await registry.invoke("connector_list", {})

        @mcp.tool()
        async def connector_status(connector: str) -> dict:
            """Inspect registration and mode of a local connector, not external health."""
            return await registry.invoke("connector_status", {"connector": connector})

        @mcp.tool()
        async def connector_tools_list(connector: str) -> dict:
            """List the explicitly allowlisted read-only operations and argument types."""
            return await registry.invoke("connector_tools_list", {"connector": connector})

        @mcp.tool()
        async def connector_invoke(connector: str, tool: str, arguments: dict) -> dict:
            """Invoke one allowlisted local read operation with existing authorization and quota checks."""
            return await registry.invoke("connector_invoke", {"connector": connector, "tool": tool, "arguments": arguments})

    if cloud is not None:
        @mcp.tool()
        async def cloud_ai_probe() -> dict:
            """Run one metered fixed synthetic AI diagnostic. No user data is sent."""
            return await cloud.invoke("cloud_ai_probe", {})

        @mcp.tool()
        async def cloud_browser_probe() -> dict:
            """Render a fixed synthetic page in Browser Run. Return PNG metadata."""
            return await cloud.invoke("cloud_browser_probe", {})

        @mcp.tool()
        async def cloud_workflow_start() -> dict:
            """Start a metered two-step synthetic workflow, without external side effects."""
            return await cloud.invoke("cloud_workflow_start", {})

        @mcp.tool()
        async def cloud_workflow_status(workflow_id: str) -> dict:
            """Inspect an owned synthetic workflow under the same durable budget."""
            return await cloud.invoke("cloud_workflow_status", {"workflow_id":workflow_id})

    if missions is not None:
        @mcp.tool()
        async def mission_capabilities() -> dict:
            """Discover actual registered project-neutral mission operations and evidence fields."""
            return missions.capabilities()

        @mcp.tool()
        async def mission_run(goal: str, request_id: str, steps: list[dict]) -> dict:
            """Execute a caller-planned mission. Each step has id, tool, arguments, depends_on, expect. Dependencies refer to earlier steps. Use a fresh UUID for a new plan; a repeated ID never replays actions during journal retention. Existing grants and quotas apply."""
            return await missions.run(goal, request_id, steps)

        @mcp.tool()
        async def mission_status(mission_id: str) -> dict:
            """Read your own durable mission evidence, without replaying or returning raw content."""
            return await missions.status(mission_id)

    inner = mcp.streamable_http_app()
    sdk_lifespan = inner.router.lifespan_context

    @asynccontextmanager
    async def application_lifespan(app):
        # FastMCP's low-level lifespan is per stateless request. Keep real
        # browser pools and maintenance at the ASGI application lifetime.
        async with sdk_lifespan(app):
            maintenance = asyncio.create_task(runtime.maintain())
            job_stop = asyncio.Event()
            job_worker = asyncio.create_task(jobs.run(job_stop)) if jobs is not None else None
            try:
                yield
            finally:
                job_stop.set()
                try:
                    if job_worker is not None:
                        await job_worker
                finally:
                    maintenance.cancel()
                    with suppress(asyncio.CancelledError):
                        await maintenance
                    await runtime.shutdown()

    inner.router.lifespan_context = application_lifespan
    return PublicMcpGuard(inner, verifier), mcp, runtime
