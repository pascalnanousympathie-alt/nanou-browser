import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from profile_preflight import inspect_profile


class Connection:
    def __init__(self, tls=True, slot=(1,)):
        self.pgconn = SimpleNamespace(ssl_in_use=tls)
        self.slot = slot
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql):
        self.queries.append(sql)
        return SimpleNamespace(fetchone=lambda: self.slot)


def setup():
    store = SimpleNamespace(dsn="synthetic-dsn-never-print", verify_identity=Mock())
    return store, Mock(return_value=store)


def test_config_only_does_not_connect_or_enable():
    store, loader = setup()
    connector = Mock()
    report, code = inspect_profile({}, load_config=loader, connector=connector)
    assert code == 0 and report["configuration"] == "pass"
    assert report["feature_enabled"] is False and report["activation_ready"] is False
    assert report["tls"] == "not_checked"
    connector.assert_not_called()
    store.verify_identity.assert_not_called()


def test_connect_checks_role_and_slot_without_reading_sealed():
    store, loader = setup()
    conn = Connection()
    report, code = inspect_profile({}, connect=True, load_config=loader, connector=lambda _: conn)
    assert code == 0
    assert all(report[key] == "pass" for key in ("configuration", "tls", "runtime_role", "snapshot_slot"))
    assert report["activation_ready"] is False
    assert report["network_egress"] == "not_verified"
    assert report["owner_consent_ui"] == "not_verified"
    store.verify_identity.assert_called_once_with(conn)
    assert conn.queries == ["SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = '8s'",
                            "SELECT id FROM nanou_private_profiles.snapshot WHERE id=1"]


@pytest.mark.parametrize("case,stage", [("config", "configuration"), ("connect", "tls"),
                                           ("no_tls", "tls"), ("role", "runtime_role"),
                                           ("slot", "snapshot_slot")])
def test_fail_closed_and_never_report_secret(case, stage):
    store, loader = setup()
    error = RuntimeError("synthetic-sensitive-value")
    conn = Connection(tls=case != "no_tls", slot=None if case == "slot" else (1,))
    connector = Mock(return_value=conn)
    if case == "config":
        loader.side_effect = error
    elif case == "connect":
        connector.side_effect = error
    elif case == "role":
        store.verify_identity.side_effect = error
    report, code = inspect_profile({"NANOU_PRIVATE_PROFILE_ENABLED": "true"}, connect=True,
                                   load_config=loader, connector=connector)
    assert code == 1 and report[stage] == "fail"
    assert report["activation_ready"] is False and report["feature_enabled"] is True
    assert "synthetic-" not in json.dumps(report)
    if case == "config":
        connector.assert_not_called()
    if case == "no_tls":
        assert conn.queries == []
        store.verify_identity.assert_not_called()
