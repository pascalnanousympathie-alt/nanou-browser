"""Opt-in local connector directory and read-only orchestration.

No external MCP connection, network URL, credential, arbitrary callable,
shell, or identity delegated by caller. Existing modules enforce their
own authorization and quotas on every invocation.
"""
from __future__ import annotations

import asyncio
import json

from public_runtime import PRINCIPAL, PublicSandboxRuntime
from tenant_policy import TenantContext

TOOLS = frozenset({"connector_list", "connector_status",
                   "connector_tools_list", "connector_invoke"})
BROWSER = {
    "browser_session_status": {"session_id": str},
    "browser_snapshot": {"session_id": str},
    "browser_form_controls": {"session_id": str},
}
WORKSPACE = {
    "file_list": {},
    "file_info": {"path": str},
    "file_read": {"path": str, "offset": int},
    "file_search": {"query": str},
}
JOBS = {
    "agent_progress": {"job_id": str},
    "agent_history": {},
    "agent_checkpoint": {"job_id": str},
}
MAX_ARGUMENT_BYTES = 4096


class LocalConnectorRegistry:
    """Static server-composed routes; not a remote connector client."""

    def __init__(self, runtime, *, workspace=None, jobs=None):
        if not isinstance(runtime, PublicSandboxRuntime):
            raise TypeError("Dedicated runtime required.")
        self.runtime = runtime
        self.workspace = workspace
        self.jobs = jobs
        if workspace is not None:
            from public_workspace import SandboxWorkspace
            if not isinstance(workspace, SandboxWorkspace) or workspace.ledger is not runtime.gate.ledger:
                raise ValueError("Dedicated workspace required.")
        if jobs is not None:
            from public_jobs import StaticJobManager
            if not isinstance(jobs, StaticJobManager) or jobs.workspace is not workspace:
                raise ValueError("Dedicated job manager required.")
        self._routes = {"browser": BROWSER}
        if workspace is not None:
            self._routes["workspace"] = WORKSPACE
        if jobs is not None:
            self._routes["jobs"] = JOBS

    def _authorized(self):
        return isinstance(PRINCIPAL.get(), TenantContext)

    def _describe(self, connector):
        return {"connector": connector, "transport": "local",
                "registered": True, "mode": "read_only",
                "external_connection": False,
                "tool_count": len(self._routes[connector]),
                "authorization": "checked_on_each_call"}

    async def invoke(self, name, args):
        if not self._authorized() or name not in TOOLS:
            return {"error": "Connector unavailable."}
        fields = {"connector_list": set(),
                  "connector_status": {"connector"},
                  "connector_tools_list": {"connector"},
                  "connector_invoke": {"connector", "tool", "arguments"}}
        if not isinstance(args, dict) or set(args) != fields[name]:
            return {"error": "Invalid connector arguments."}
        try:
            if name == "connector_list":
                return {"connectors": [self._describe(c) for c in sorted(self._routes)]}
            connector = args["connector"]
            if not isinstance(connector, str) or connector not in self._routes:
                raise ValueError("Unknown connector.")
            if name == "connector_status":
                # Registration is not a health check or proof of an external connection.
                return self._describe(connector)
            allowed = self._routes[connector]
            if name == "connector_tools_list":
                return {"connector": connector, "tools": [
                    {"name": tool, "arguments": {k: t.__name__ for k, t in schema.items()},
                     **({"optional": ["session_id"]} if tool == "browser_session_status" else {})}
                    for tool, schema in sorted(allowed.items())]}
            tool, values = args["tool"], args["arguments"]
            if connector == "browser" and tool == "browser_session_status" and values == {}:
                values = {"session_id": ""}
            if (not isinstance(tool, str) or tool not in allowed
                    or not isinstance(values, dict) or set(values) != set(allowed[tool])):
                raise ValueError("Invalid connector tool or arguments.")
            if any(type(values[k]) is not t for k, t in allowed[tool].items()):
                raise ValueError("Invalid connector argument type.")
            if len(json.dumps(values, ensure_ascii=False, allow_nan=False).encode("utf-8")) > MAX_ARGUMENT_BYTES:
                raise ValueError("Connector arguments too large.")
            # Preserve request principal, resource checks and metering.
            # Do not reserve credits here: the selected module does so once.
            if connector == "browser":
                return await self.runtime.invoke(tool, values)
            engine = self.workspace if connector == "workspace" else self.jobs
            return await asyncio.to_thread(engine.invoke, tool, values)
        except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError):
            return {"error": "Connector operation rejected."}
        except Exception:
            return {"error": "Connector operation unavailable."}
