"""Actual isolated PostgreSQL, restricted runtime, revision and encryption checks."""
import os
import shutil
from multiprocessing import get_context
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import psycopg
import pytest
from cryptography.exceptions import InvalidTag
from private_profile_store import PostgresProfileStore

KEY = bytes(range(32))
ORIGIN = "https://example.org"
OWNER = "synthetic-ci-owner"
STATE = {"cookies": [{"name": "test_cookie", "value": "synthetic-ci-cookie",
                    "domain": "example.org", "path": "/", "expires": -1,
                    "httpOnly": True, "secure": True, "sameSite": "Lax"}],
         "origins": [{"origin": ORIGIN, "localStorage": [{"name": "test", "value": "synthetic-ci-state"}]}]}


def test_postgres_profile_reopen_and_revocation():
    dsn = os.environ["NANOU_TEST_PRIVATE_PROFILE_DSN"]
    def invoke(operation, **args):
        with psycopg.connect(dsn) as conn:
            PostgresProfileStore.verify_identity(conn)
            return PostgresProfileStore.operate_connection(conn, KEY, OWNER, ORIGIN, operation, args)
    assert invoke("status") == {"profile": None}
    def create(_):
        try:
            return invoke("save", state=STATE, expected_profile_id=None, ttl_seconds=3600)
        except ValueError:
            return {"conflict": True}
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(create, range(3)))
    winners = [x for x in results if "profile" in x]
    assert len(winners) == 1
    record = winners[0]["profile"]
    assert invoke("status") == {"profile": record}
    assert invoke("load", profile_id=record["profile_id"]) == STATE
    with psycopg.connect(dsn) as conn:
        blob = conn.execute("SELECT sealed FROM nanou_private_profiles.snapshot WHERE id=1").fetchone()[0]
        assert b"synthetic-ci-cookie" not in blob and b"synthetic-ci-state" not in blob
    with pytest.raises(InvalidTag):
        with psycopg.connect(dsn) as conn:
            PostgresProfileStore.operate_connection(conn, b"x"*32, OWNER, ORIGIN, "status", {})
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(dsn) as conn:
            conn.execute("DELETE FROM nanou_private_profiles.snapshot")
    assert invoke("revoke", profile_id=record["profile_id"]) == {"revoked": True}
    assert invoke("status") == {"profile": None}
    with pytest.raises(ValueError):
        invoke("load", profile_id=record["profile_id"])


def _theme_roundtrip(phase):
    """Each phase runs in a fresh Python process and an empty browser."""
    from playwright.sync_api import sync_playwright

    def invoke(operation, **args):
        with psycopg.connect(os.environ["NANOU_TEST_PRIVATE_PROFILE_DSN"]) as conn:
            PostgresProfileStore.verify_identity(conn)
            return PostgresProfileStore.operate_connection(conn, KEY, OWNER, ORIGIN, operation, args)

    # Only a synthetic theme preference is allowed in this fixture.
    expected = {"cookies": [], "origins": [{"origin": ORIGIN, "localStorage": [
        {"name": "theme", "value": "nanou-ci-blue"}]}]}
    profile = invoke("status")["profile"]
    if phase == "after_revoke":
        assert profile is None
        return
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=shutil.which("google-chrome") or shutil.which("chromium"),
            headless=True)
        try:
            context = browser.new_context(service_workers="block")
            context.route("**/*", lambda route: route.fulfill(
                content_type="text/html", body="<title>Theme fixture</title>"
            ) if route.request.url == ORIGIN + "/" else route.abort())
            page = context.new_page()
            page.goto(ORIGIN + "/")
            read_theme = "() => localStorage.getItem('theme')"
            assert page.evaluate(read_theme) is None
            if phase == "save":
                assert profile is None
                page.evaluate("() => localStorage.setItem('theme', 'nanou-ci-blue')")
                theme = page.evaluate(read_theme)
                assert theme == "nanou-ci-blue"
                data = {"cookies": [], "origins": [{"origin": ORIGIN, "localStorage": [
                    {"name": "theme", "value": theme}]}]}
                invoke("save", state=data, expected_profile_id=None, ttl_seconds=600)
            else:
                assert phase == "restore" and profile
                saved = invoke("load", profile_id=profile["profile_id"])
                assert saved == expected
                theme = saved["origins"][0]["localStorage"][0]["value"]
                page.evaluate("value => localStorage.setItem('theme', value)", theme)
                page.reload()
                assert page.evaluate(read_theme) == "nanou-ci-blue"
                assert invoke("revoke", profile_id=profile["profile_id"]) == {"revoked": True}
        finally:
            browser.close()


def test_chromium_theme_across_process_restart():
    for phase in ("save", "restore", "after_revoke"):
        with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
            pool.submit(_theme_roundtrip, phase).result(timeout=60)
