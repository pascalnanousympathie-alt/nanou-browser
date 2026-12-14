"""One-shot synthetic hosted workspace QA. Never use production credentials.

Run as the dedicated free Render QA service. Source and restore must be
separate empty branches, distinct from the real private workspace branch.
Only boolean results are served; no source, ciphertext, credentials or keys.
"""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import hashlib
import json
import os
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psycopg
from private_workspace_store import PostgresWorkspaceStore, validate_dsn, reopen

TABLE = "nanou_private_workspace.snapshot"
PATH = "qa/hosted-proof.txt"
MARKER = "Synthetic hosted persistence proof"


def checked_dsn(name, expected_host):
    dsn = validate_dsn(os.environ[name])
    host = urlsplit(dsn).hostname
    if not host or host != expected_host:
        raise ValueError("Unexpected QA target")
    return dsn


def run_qa():
    if os.environ.get("NANOU_HOSTED_QA") != "synthetic-v1":
        raise ValueError("QA not enabled")
    hosts = [os.environ[name] for name in (
        "NANOU_HOSTED_QA_SOURCE_HOST", "NANOU_HOSTED_QA_RESTORE_HOST",
        "NANOU_HOSTED_QA_PRIMARY_HOST")]
    if len(set(hosts)) != 3:
        raise ValueError("QA branches must be distinct")
    source = checked_dsn("NANOU_HOSTED_QA_SOURCE_DSN", hosts[0])
    restore = checked_dsn("NANOU_HOSTED_QA_RESTORE_DSN", hosts[1])
    key = secrets.token_bytes(32)
    checks = {}

    def snapshot(dsn):
        with psycopg.connect(dsn, connect_timeout=8) as connection:
            PostgresWorkspaceStore.verify_connection(connection)
            return connection.execute(f"SELECT sealed FROM {TABLE} WHERE id=1").fetchone()[0]

    # Never overwrite an existing snapshot, even if this QA service restarts.
    if snapshot(source) is not None or snapshot(restore) is not None:
        raise ValueError("QA branches are not empty")
    checks["verified_tls_and_least_privilege"] = True

    def invoke(dsn, operation, **arguments):
        return PostgresWorkspaceStore(dsn, key).invoke(operation, arguments)

    created = invoke(source, "file_create", path=PATH, text=MARKER)
    assert created.get("revision")
    readback = invoke(source, "file_read", path=PATH, offset=0)
    assert readback["text"] == MARKER
    assert readback["revision"] == created["revision"]
    checks["hosted_save_reopen"] = True

    def append(index):
        return invoke(source, "file_append", path=PATH, revision=created["revision"],
                      text=f" synthetic-{index}")

    with ThreadPoolExecutor(max_workers=2) as pool:
        changes = list(pool.map(append, range(2)))
    assert sum("revision" in item for item in changes) == 1
    latest = invoke(source, "file_read", path=PATH, offset=0)
    assert latest["text"].startswith(MARKER)
    assert latest["revision"] != created["revision"]
    checks["concurrent_revision_control"] = True

    blob = bytes(snapshot(source))
    assert MARKER.encode() not in blob and PATH.encode() not in blob
    assert reopen(blob, key)._operate("file_read", {"path": PATH, "offset": 0}) == latest
    wrong = PostgresWorkspaceStore(source, secrets.token_bytes(32)).invoke(
        "file_read", {"path": PATH, "offset": 0})
    assert "error" in wrong and "text" not in wrong
    checks["encrypted_at_rest_wrong_key_rejected"] = True

    # Copy only ciphertext across independently hosted branches, using the
    # restricted runtime role and an empty-target guard. The key remains in
    # process memory outside both databases.
    with psycopg.connect(restore, connect_timeout=8) as connection:
        PostgresWorkspaceStore.verify_connection(connection)
        updated = connection.execute(f"UPDATE {TABLE} SET sealed=%s WHERE id=1 AND sealed IS NULL",
                                     (blob,))
        assert updated.rowcount == 1
    assert hashlib.sha256(bytes(snapshot(restore))).digest() == hashlib.sha256(blob).digest()
    recovered = invoke(restore, "file_read", path=PATH, offset=0)
    assert recovered == latest
    checks["encrypted_backup_restore_distinct_host"] = True
    checks["restored_revision_and_content_match"] = True
    return {"status": "PASS", "synthetic_only": True, "checks": checks}


def main():
    try:
        evidence = run_qa()
    except Exception as exc:
        evidence = {"status": "FAIL", "synthetic_only": True,
                    "error_type": type(exc).__name__}
    # Deliberately no tracebacks, DSNs, data, ciphertext or keys in logs.
    print("HOSTED_STORAGE_QA " + json.dumps(evidence, sort_keys=True), flush=True)
    payload = json.dumps(evidence, sort_keys=True).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/healthz":
                self.send_error(404)
                return
            self.send_response(200 if evidence["status"] == "PASS" else 503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    with HTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
