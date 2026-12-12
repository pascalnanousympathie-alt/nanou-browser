# Nanou Workspace Companion (local only)

A separate owner-local stdio MCP process for a single canonical project root.
It is intentionally not copied into the public browser service Docker image
and does not use any Nanou Browser Android, Nanoumada, LudoMada, or Mada
Commander credentials.

Implemented tools: workspace_tree, workspace_read, workspace_search,
workspace_preview_write. These are bounded reads and non-mutating diffs.
No shell execution, network listener, arbitrary path access, Git mutations,
build, deletion, or deployment is exposed. Hidden paths, sensitive filenames,
common secret patterns, symlinks, hardlinks, and unsupported file types are
blocked. Secret-pattern detection is defense in depth, not a guarantee;
keep actual secrets outside the owner-approved project root.

Run from a Python environment containing the service MCP requirements:

    python agent-service/workspace_companion/mcp_stdio.py --root /absolute/project serve

The root is configured by the owner, not an MCP argument. To create a
new file, review its proposed content and digest first, then run the
owner-local create-new CLI with --path, --source, and --approved-sha256.
The CLI asks for explicit CREATE confirmation and uses an atomic no-replace
operation. An existing file is never overwritten. Existing-file patches
are preview-only and must be reviewed and applied by the local owner.
No direct connection from the hosted browser to the owner's filesystem
exists; production gateway/permissions and build runners remain future work.

Only POSIX directory descriptor platforms are supported by this first
implementation. Tests use temporary directories and generated examples,
never real user projects.
