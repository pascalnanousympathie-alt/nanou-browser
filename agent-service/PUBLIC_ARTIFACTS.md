# Optional native artifact generation

Development-only, synthetic workspace content. No deployment, owner
preview change, private document, external URL fetch, uploaded template,
arbitrary host path, script, macro or formula execution is enabled.

The optional NativeArtifactEngine uses the exact same SandboxWorkspace
and ledger as the MCP runtime. Its constructor fails closed if any of
the four native renderer libraries is absent. The default entrypoint
and owner Docker image do not enable this optional composition.
requirements-artifacts.txt specifies the tested top-level renderer
versions; requirements-artifacts-test.txt adds the PDF reader used in
round-trip tests. These are not a complete transitive dependency lock
or security audit.

## Available tools

- document_create: DOCX title and 1-24 paragraphs, with bounded text.
- spreadsheet_create: XLSX table of up to 8 columns and 40 data rows.
  Strings are explicitly stored as literal cells, including strings
  starting with an equals sign; no formula evaluation or macros.
- presentation_create: PPTX title and 1-8 slides, each with a short title
  and 1-5 bounded bullet points. Fixed 16:9 layout, no external templates.
- pdf_create: PDF title and bounded paragraphs with page wrapping and
  page numbers. Initial font repertoire is Windows-1252 Latin text;
  unsupported glyphs are rejected rather than silently substituted.

All tools accept explicit structured input, not a program or template.
Request payload is limited to 24,000 UTF-8 bytes and renderer text
limits also apply. Generated files must fit the existing 256 KiB file
limit and workspace/global storage limits. No overwrite: existing
destinations and directory/path conflicts are rejected. Metadata is
returned to MCP, and bytes are stored as an inert binary virtual file.
The existing authenticated human attachment-download route can retrieve
the result. Model file_read does not return the binary bytes.

Tenant identity comes from verified request context. A current
independent human workspace grant, matching file extension, bounded
input, recognized-secret-pattern checks and available credits are
required. Render, one-credit reservation and file creation happen in
one serialized ledger transaction. Failed rendering or storage rolls
back the charge and creates no file. Revocation serializes with the
transaction; it does not undo an already committed artifact. This
small sandbox is not a production-scale artifact worker. Pattern
matching is not a complete secret detector, and workspace bytes are
not encrypted. Do not use actual confidential data.

Pass the explicitly instantiated NativeArtifactEngine as the
artifacts parameter of create_public_mcp_app, with the same workspace.
When browser, workspace, jobs and artifacts are all explicitly
composed, the development MCP factory registers 28 tools. The
default public factory still registers 8 browser tools; the hosted
owner preview is unchanged.

## Validation scope

The native renderer was tested in a separate local Python environment
with python-docx 1.2.0, openpyxl 3.1.5, python-pptx 1.0.2, reportlab
4.4.9 and pypdf 5.9.0. All five native round-trip and input-validation
tests passed. The renderer source was copied to the repository with
matching SHA-256
43dee769dcb572306265ac94fbafda250f345dabc85ae1dc0de7c20f9d4db06a.
Representative generated DOCX, PDF and two PPTX slides were rendered
and visually inspected. XLSX values and literal cell types were
verified by reopening; the separate spreadsheet visual-preview
library was unavailable. These are simple bounded templates, not
proof of correct visual layout for every possible input.

The Android/Termux development device does not have the optional
native libraries. No extra dependency installation or hosted worker
was performed. MCP/ledger boundary tests explicitly substitute a
synthetic renderer. The separate renderer tests use real native
libraries. This is not a native-artifact E2E run on the deployed MCP
server. Complete dependency/security review, real combined E2E,
worker resource isolation and public release gates remain required.

## Recorded integration verification (2026-12-13)

- Debian targeted MCP/ledger/job regression: 4 passed, one native test
  module skipped because its optional libraries are not installed,
  zero failures. Existing Starlette/httpx deprecation warning.
- Separate native format tests: 5 passed with actual libraries.
- The preceding job-manager commit passed all 286 Python tests with
  PostgreSQL enabled, and the JavaScript panel test passed. That full
  suite was not rerun after this optional artifact-only integration.
- No deployed MCP native generation or real cloud worker was tested.
