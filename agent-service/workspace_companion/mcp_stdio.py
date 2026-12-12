"""Local stdio only. No network listener, shell execution, or write tool."""
import argparse
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from workspace_access import Workspace, MAX_BYTES


def build_mcp(workspace: Workspace):
    server = FastMCP("Nanou Workspace Companion")

    def safe_call(fn, *args):
        try:
            return fn(*args)
        except (OSError, ValueError, UnicodeError):
            return {"error": "Workspace operation refused: path, format, size or protected content."}

    @server.tool()
    def workspace_tree(max_depth: int = 3) -> dict:
        """List bounded allowed source files inside the owner's configured workspace."""
        return safe_call(workspace.tree, max_depth)

    @server.tool()
    def workspace_read(path: str) -> dict:
        """Read a permitted UTF-8 code file by relative path with SHA-256."""
        return safe_call(workspace.read, path)

    @server.tool()
    def workspace_search(literal: str) -> dict:
        """Search allowed code files using a literal string; bounded results."""
        return safe_call(workspace.search, literal)

    @server.tool()
    def workspace_preview_write(path: str, text: str) -> dict:
        """Preview a code diff and SHA-256. This tool never writes any file."""
        return safe_call(workspace.preview_write, path, text)

    return server


def main():
    parser = argparse.ArgumentParser(description="Nanou owner-local workspace companion")
    parser.add_argument("--root", default=os.environ.get("NANOU_WORKSPACE_ROOT"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve")
    apply = sub.add_parser("create-new")
    apply.add_argument("--path", required=True)
    apply.add_argument("--source", required=True, type=Path)
    apply.add_argument("--approved-sha256", required=True)
    replace = sub.add_parser("replace-reviewed")
    replace.add_argument("--path", required=True)
    replace.add_argument("--source", required=True, type=Path)
    replace.add_argument("--base-sha256", required=True)
    replace.add_argument("--approved-sha256", required=True)
    args = parser.parse_args()
    if not args.root:
        parser.error("An owner-selected project root is required.")
    workspace = Workspace(args.root)
    if args.command == "serve":
        build_mcp(workspace).run(transport="stdio")
        return
    # This is not an MCP operation. Owner runs it locally after reviewing
    # the full file/diff and verifies the exact SHA shown in preview.
    with args.source.open("rb") as stream:
        payload = stream.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        parser.error("Proposed file exceeds the size limit.")
    if args.command == "replace-reviewed":
        text = payload.decode("utf-8")
        plan = workspace.preview_write(args.path, text)
        if (
            plan["base_sha256"] != args.base_sha256
            or plan["base_sha256"] is None
            or plan["proposed_sha256"] != args.approved_sha256
            or plan["truncated"]
        ):
            parser.error("Stale or incomplete review; regenerate a complete diff.")
        # Escape non-printable terminal controls, including ANSI escape bytes.
        print("".join(c if c in "\n\t" or c.isprintable() else f"\\u{ord(c):04x}"
                      for c in plan["diff"]))
        print("Base SHA-256:", plan["base_sha256"])
        print("Proposed SHA-256:", plan["proposed_sha256"])
        if input("Stop other writers; review the diff and type REPLACE: ") != "REPLACE":
            parser.error("Owner did not approve.")
        result = workspace.replace_owner_approved(
            args.path, text, args.base_sha256, args.approved_sha256
        )
        print("Verified", result["path"], result["sha256"], "changed=", result["changed"])
        return
    if input("Owner approval: type CREATE to create a new file (never overwrite): ") != "CREATE":
        parser.error("Owner did not approve.")
    result = workspace.create_owner_approved(args.path, payload.decode("utf-8"), args.approved_sha256)
    print("Created", result["path"], result["sha256"])


if __name__ == "__main__":
    main()
