"""Opt-in synthetic document creation using fixed native libraries.

No uploaded templates, macros, formula evaluation, arbitrary paths, remote
content, or confidential data. The active workspace grant and credit ledger
protect all output creation within the existing sandbox transaction.
"""
from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import json

from commercial_store import _time
from native_artifacts import FORMATS, render_native
from public_runtime import PRINCIPAL
from public_workspace import SandboxWorkspace, validate_path, text_content
from tenant_policy import TenantContext

TOOLS = frozenset(FORMATS)
MAX_REQUEST = 24000


def require_native_dependencies():
    if any(importlib.util.find_spec(name) is None for name in ("docx", "openpyxl", "pptx", "reportlab")):
        raise RuntimeError("Install the optional sandbox artifact dependencies in a dedicated worker.")


def _check_text(value, depth=0):
    if depth > 6:
        raise ValueError("Artifact input is too deeply nested.")
    if isinstance(value, str):
        text_content(value.encode("utf-8"))
    elif isinstance(value, list):
        for item in value:
            _check_text(item, depth + 1)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("Artifact object keys must be strings.")
            _check_text(key, depth + 1)
            _check_text(item, depth + 1)
    elif value is not None and type(value) not in (bool, int, float):
        raise ValueError("Unsupported artifact value.")


class NativeArtifactEngine:
    def __init__(self, workspace):
        if not isinstance(workspace, SandboxWorkspace):
            raise TypeError("Explicit dedicated synthetic workspace required.")
        require_native_dependencies()
        self.workspace = workspace
        self.ledger = workspace.ledger

    def invoke(self, name, arguments):
        ctx = PRINCIPAL.get()
        if not isinstance(ctx, TenantContext) or name not in TOOLS:
            return {"error": "Artifact operation unavailable."}
        fields = {
            "document_create": {"path", "title", "paragraphs"},
            "pdf_create": {"path", "title", "paragraphs"},
            "spreadsheet_create": {"path", "title", "headers", "rows"},
            "presentation_create": {"path", "title", "slides"},
        }
        try:
            if not isinstance(arguments, dict) or set(arguments) != fields[name]:
                raise ValueError("Invalid artifact arguments.")
            path = arguments["path"]
            if validate_path(path) != FORMATS[name]:
                raise ValueError("Artifact extension must match the requested format.")
            payload = {k: v for k, v in arguments.items() if k != "path"}
            if len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")) > MAX_REQUEST:
                raise ValueError("Artifact request exceeds the sandbox limit.")
            _check_text(payload)
            with self.ledger._transaction() as db:
                if not self.workspace._grant_active(db, ctx.account):
                    return {"error": "Independent human workspace grant required."}
                self.workspace._check_destination(db, ctx.account, path)
                self.workspace._check_capacity(db, ctx.account, 0, 1)
                stamp, month = _time(datetime.now(timezone.utc))
                if not self.ledger._consume_in_transaction(db, ctx.account, stamp, month)["allowed"]:
                    return {"error": "Monthly quota exhausted."}
                data = render_native(name, payload)
                return self.workspace._create(db, ctx.account, path, data)
        except (ValueError, UnicodeError, TypeError, RecursionError, OverflowError):
            return {"error": "Artifact rejected. Check authorization, content, format, destination or limits."}
        except Exception:
            return {"error": "Artifact generation unavailable."}
