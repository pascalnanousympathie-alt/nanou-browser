"""Human-side synthetic file transfers; no browser file picker integration."""
from __future__ import annotations

import asyncio
from html import escape
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import HTMLResponse, Response
from starlette.routing import Route

from human_console import SECURITY_HEADERS, _exact_https_host, _form, _hidden, _plain
from public_workspace import MAX_FILE, GRANT_SECONDS

MAX_UPLOAD_BODY = MAX_FILE + 16384


async def _upload_form(request):
    # Bound the entire HTTP body before using the standard multipart parser.
    # A new Request sees only the already bounded in-memory body.
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "multipart/form-data":
        raise ValueError("Unsupported upload.")
    data = bytearray()
    async with asyncio.timeout(5):
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > MAX_UPLOAD_BODY:
                raise ValueError("Upload too large.")
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": bytes(data), "more_body": False}

    bounded = Request(request.scope, receive)
    async with bounded.form(max_files=1, max_fields=3, max_part_size=4096) as form:
        pairs = form.multi_items()
        fields = dict(pairs)
        if (len(pairs) != len(fields) or set(fields) != {"csrf", "path", "confirm", "file"}
                or any(not isinstance(fields[k], str) for k in ("csrf", "path", "confirm"))
                or not isinstance(fields["file"], UploadFile)):
            raise ValueError("Invalid upload fields.")
        # Client filename is intentionally ignored; path is independently validated.
        content = await fields["file"].read(MAX_FILE + 1)
        if len(content) > MAX_FILE:
            raise ValueError("Upload too large.")
        return fields["csrf"], fields["path"], fields["confirm"], content


def create_workspace_routes(workspace, sessions, origin):
    host = urlsplit(origin).netloc

    def _authenticate(request, *, post=False):
        if not _exact_https_host(request.scope, host):
            return None, _plain("Not found.", 404)
        session = sessions.get(request)
        if session is None:
            return None, _plain("Independent human login required.", 401)
        if post and (request.headers.getlist("origin") != [origin]
                     or request.headers.get("sec-fetch-site") not in (None, "same-origin")):
            return None, _plain("Origin rejected.", 403)
        return session, None

    def _form_html(csrf, action, label, fields=None, confirmation=False):
        hidden = _hidden("csrf", csrf) + _hidden("action", action)
        for k, v in (fields or {}).items():
            hidden += _hidden(k, v)
        if confirmation:
            hidden += '<label><input type="checkbox" name="confirm" value="yes" required> I approve this action.</label>'
        return '<form method="post" action="/human/files/action">' + hidden + '<button>' + escape(label) + '</button></form>'

    async def render(session, notice=""):
        data = await asyncio.to_thread(workspace.human_list, session.ctx)
        csrf = sessions.prepare_form(session)
        items = [
            '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Nanou | Test files</title>',
            '<style>body{font:16px system-ui,sans-serif;background:#151515;color:#eee;max-width:900px;margin:auto;padding:24px}section{border:1px solid #555;padding:16px;margin:16px 0;border-radius:10px}a{color:#ff9c50}button{background:#ff8a32;color:#111;padding:10px;border-radius:6px;border:0;font-weight:700}label,input,button{margin:5px}label{display:block}code{overflow-wrap:anywhere}form{margin:12px 0}</style>',
            '<a href="/human">Back to manual browser</a><h1>Synthetic file workspace</h1>',
            '<p>Only synthetic test files. Never upload passwords, credentials or private data. This is not your device filesystem.</p>',
            '<p role="status">' + escape(notice) + '</p>',
            '<section><h2>AI permission</h2>',
        ]
        if data["grant_expires_at"]:
            items.append("<p>Temporary model read/write grant active.</p>")
            items.append(_form_html(csrf, "revoke", "Revoke AI access"))
        else:
            items.append("<p>Model access denied by default.</p>")
            items.append(_form_html(csrf, "grant", "Allow AI read/write for five minutes", confirmation=True))
        items.extend([
            '</section><section><h2>Upload a new file</h2>',
            '<p>256 KiB per file; 32 files and 2 MiB total. Uploading revokes existing model access. No overwrite.</p>',
            '<form enctype="multipart/form-data" method="post" action="/human/files/upload">',
            _hidden("csrf", csrf),
            '<label>Relative path <input name="path" required maxlength="240" placeholder="notes/demo.txt"></label>',
            '<label>File <input type="file" name="file" required></label>',
            '<label><input type="checkbox" name="confirm" value="yes" required> This is a synthetic test file.</label>',
            '<button>Upload</button></form></section><section><h2>Stored files</h2>',
        ])
        if not data["files"]:
            items.append("<p>No files.</p>")
        for item in data["files"]:
            path, revision = item["path"], item["revision"]
            items.append('<p><code>' + escape(path) + '</code> (' + str(item["size"]) + ' bytes)</p>')
            items.append(_form_html(csrf, "download", "Download attachment", {"path": path}))
            items.append(_form_html(csrf, "remove", "Remove saved test file",
                                    {"path": path, "revision": revision}, confirmation=True))
        items.append("</section></html>")
        return HTMLResponse("".join(items), headers=SECURITY_HEADERS)

    async def page(request):
        session, failure = _authenticate(request)
        if failure is not None:
            return failure
        try:
            return await render(session)
        except Exception:
            return _plain("Workspace unavailable.", 503)

    async def upload(request):
        session, failure = _authenticate(request, post=True)
        if failure is not None:
            return failure
        try:
            csrf, path, confirm, data = await _upload_form(request)
            if not sessions.consume_form(session, csrf):
                return _plain("Consent form rejected.", 403)
            if confirm != "yes":
                raise ValueError("Explicit consent required.")
            await asyncio.to_thread(workspace.human_upload, session.ctx, path, data)
            return await render(session, "Synthetic file uploaded. Model access revoked.")
        except Exception:
            return _plain("Upload unavailable or rejected.", 400)

    async def action(request):
        session, failure = _authenticate(request, post=True)
        if failure is not None:
            return failure
        try:
            data = await _form(request)
            if not sessions.consume_form(session, data.pop("csrf", "")):
                return _plain("Consent form rejected.", 403)
            verb = data.pop("action", "")
            fields = {"grant": {"confirm"}, "revoke": set(),
                      "download": {"path"}, "remove": {"path", "revision", "confirm"}}
            if verb not in fields or set(data) != fields[verb]:
                raise ValueError("Invalid file action.")
            if "confirm" in data and data["confirm"] != "yes":
                raise ValueError("Explicit consent required.")
            if verb == "grant":
                await asyncio.to_thread(workspace.human_grant, session.ctx)
                return await render(session, "Temporary AI workspace access granted.")
            if verb == "revoke":
                await asyncio.to_thread(workspace.human_revoke, session.ctx)
                return await render(session, "AI workspace access revoked.")
            if verb == "remove":
                await asyncio.to_thread(workspace.human_remove, session.ctx, data["path"], data["revision"])
                return await render(session, "Saved test file removed.")
            meta, content = await asyncio.to_thread(workspace.human_download, session.ctx, data["path"])
            filename = PurePosixPath(meta["path"]).name  # already strict ASCII validated
            return Response(content, media_type="application/octet-stream",
                            headers={**SECURITY_HEADERS, "Content-Disposition": 'attachment; filename="' + filename + '"'})
        except Exception:
            return _plain("Workspace action unavailable or rejected.", 400)

    return [Route("/human/files", page, methods=["GET"]),
            Route("/human/files/upload", upload, methods=["POST"]),
            Route("/human/files/action", action, methods=["POST"])]
