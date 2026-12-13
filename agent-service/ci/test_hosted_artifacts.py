"""Hosted CI: real MCP transport, PostgreSQL and native formats."""
from io import BytesIO
import os
from uuid import uuid4

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from pypdf import PdfReader
from starlette.testclient import TestClient

from postgres_sandbox import PostgresSandboxLedger
from public_artifacts import NativeArtifactEngine
from public_mcp import create_public_mcp_app
from public_workspace import SandboxWorkspace
from tenant_policy import SandboxTenantGate
from test_public_mcp import OWNER_CONFIG, FakePool, keys, verifier, issue, call
from test_human_console import MCP_ORIGIN, context


def test_real_native_generation_through_mcp_and_postgres(verifier, keys):
    ledger = PostgresSandboxLedger(os.environ["NANOU_TEST_POSTGRES_DSN"], pro_price_mga=25000)
    workspace = SandboxWorkspace(ledger)
    engine = NativeArtifactEngine(workspace)
    subject = "hosted-ci-" + str(uuid4())
    a = context(subject)
    app, _, _ = create_public_mcp_app(verifier, SandboxTenantGate(ledger), lambda: FakePool([]),
                                      owner_settings=OWNER_CONFIG, workspace=workspace, artifacts=engine)
    token = issue(keys, subject)
    workspace.human_grant(a)
    try:
        with TestClient(app, base_url=MCP_ORIGIN) as client:
            for tool, args in (
                ("document_create", {"path": "demo.docx", "title": "CI document", "paragraphs": ["Synthetic report"]}),
                ("spreadsheet_create", {"path": "demo.xlsx", "title": "CI table", "headers": ["Value"], "rows": [["=1+1"]]}),
                ("presentation_create", {"path": "demo.pptx", "title": "CI deck", "slides": [{"title": "CI slide", "bullets": ["Synthetic report"]}]}),
                ("pdf_create", {"path": "demo.pdf", "title": "CI PDF", "paragraphs": ["Synthetic report"]}),
            ):
                result = call(client, token, tool, **args)
                assert result["path"] == args["path"], result
        def stored(path):
            return BytesIO(workspace.human_download(a, path)[1])
        assert Document(stored("demo.docx")).paragraphs[0].text == "CI document"
        cell = load_workbook(stored("demo.xlsx")).active["A2"]
        assert cell.value == "=1+1" and cell.data_type == "s"
        assert len(Presentation(stored("demo.pptx")).slides) == 1
        assert "CI PDF" in PdfReader(stored("demo.pdf")).pages[0].extract_text()
        assert len(workspace.human_list(a)["files"]) == 4
    finally:
        for item in workspace.human_list(a)["files"]:
            workspace.human_remove(a, item["path"], item["revision"])
        workspace.human_revoke(a)
