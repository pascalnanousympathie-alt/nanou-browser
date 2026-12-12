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
operation. The create-new operation never overwrites. An existing-file edit can instead
be applied through the owner-local replace-reviewed command:

    python agent-service/workspace_companion/mcp_stdio.py --root /absolute/project replace-reviewed --path src/example.py --source /absolute/reviewed-proposal.py --base-sha256 <base-sha256> --approved-sha256 <proposed-sha256>

This prints the complete diff and both digests and requires the owner to
type REPLACE. A truncated diff, stale digest, missing file, symbolic link,
hardlink, non-owner file or group/world-writable file is refused. The command
uses a same-directory temporary file, cooperative advisory lock, identity and
digest rechecks, atomic rename, mode preservation and post-write verification.
It is **local-only**; no MCP write action is added. Stop editors, builds and
other writers before invoking. Advisory locks do not protect against
non-cooperative concurrent writers, and atomic rename is not a filesystem
compare-and-swap. Do not use on special files, untrusted/shared directories,
or dirty work that has not been expressly reviewed. This initial implementation
does not preserve arbitrary ACLs, extended attributes or special metadata;
use it for ordinary project source files only.
No direct connection from the hosted browser to the owner's filesystem
exists; production gateway/permissions and build runners remain future work.

Only POSIX directory descriptor platforms are supported by this first
implementation. Tests use temporary directories and generated examples,
never real user projects.
