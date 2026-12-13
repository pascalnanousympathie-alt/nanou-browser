# Optional local connector orchestration

This is a development-only directory and dispatcher for already-composed
local modules. It does not connect to external MCP servers, ChatGPT
connectors, Gmail, GitHub, third-party accounts, tokens, or arbitrary URLs.
The owner preview and default public entrypoint remain unchanged.

Explicit connectors=True in create_public_mcp_app enables four tools:

- connector_list: enumerate registered local modules.
- connector_status: show registration and read-only mode, not health.
- connector_tools_list: list the fixed supported operations and types.
- connector_invoke: invoke one allowlisted local read operation.

Browser is always registered in this optional directory. Workspace and jobs
appear only if their exact dedicated instances are explicitly composed.
The allowlist has three browser inspection, four workspace read, and
three job inspection operations. There are no writes, credentials, shell,
remote URLs, recursive dispatch, arbitrary method resolution or caller
supplied identity. Arguments must match exact fields and types and fit
a 4096-byte JSON budget. Results come from the existing trusted module.

The caller's verified request context is preserved. All original tenant,
session, manual-lease, human-grant and job-generation checks continue to
apply. The connector layer does not consume an extra credit; the original
module handles charging. Directory metadata is unmetered. The fully
composed optional sandbox registers 32 MCP tools with this addition
(8 browser, 8 workspace, 8 job/report, 4 native artifacts, 4 directory).
This is not the deployed tool inventory.

External multi-MCP orchestration still requires independently approved
provider-specific OAuth, per-account encrypted credentials, destination
allowlists, schema validation, data-minimization, independent user consent
for writes and explicit revocation. No generic external MCP proxy or
public customer compute worker is enabled.
