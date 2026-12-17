from types import SimpleNamespace

import pytest

from memory_profile import discard_disconnected_sessions


@pytest.mark.parametrize("browser", [None, SimpleNamespace(is_connected=lambda: True)])
def test_only_confirmed_disconnect_discards_handles(browser):
    active = object()
    sessions = {"active": active}
    revoked = []
    assert discard_disconnected_sessions(browser, sessions, revoked.append) == 0
    assert sessions == {"active": active}
    assert revoked == []


def test_disconnected_handles_and_approvals_are_invalidated_once():
    browser = SimpleNamespace(is_connected=lambda: False)
    sessions = {"old-a": object(), "old-b": object()}
    revoked = []
    assert discard_disconnected_sessions(browser, sessions, revoked.append) == 2
    assert not sessions
    assert revoked == ["old-a", "old-b"]
    assert discard_disconnected_sessions(browser, sessions, revoked.append) == 0
    assert revoked == ["old-a", "old-b"]


def test_connection_probe_failure_is_not_treated_as_confirmed_disconnect():
    def unknown():
        raise RuntimeError("probe unavailable")

    sessions = {"active": object()}
    revoked = []
    with pytest.raises(RuntimeError, match="probe unavailable"):
        discard_disconnected_sessions(SimpleNamespace(is_connected=unknown), sessions, revoked.append)
    assert list(sessions) == ["active"] and revoked == []
