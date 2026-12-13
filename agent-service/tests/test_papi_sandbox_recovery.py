import httpx
import pytest

from papi_sandbox_readback import PapiSandboxReadback
from papi_sandbox_recovery import reconcile_known_orders
from test_commercial_store import A, B, NOW, QUOTE, ledger, paid
from test_papi_readback import KEY, fixture, fake_client, respond
from test_papi_recovery_webhook import claimed


def reader():
    return PapiSandboxReadback(KEY, sandbox_shop_verified=True)


def test_recover_missing_callback_once_and_never_invent_receipt(ledger, monkeypatch):
    order, active = claimed(ledger)
    _, rb = paid(order, active)
    calls = []
    handler = respond(rb)

    def get_only(request):
        assert request.method == "GET"
        calls.append(request.method)
        return handler(request)

    fake_client(monkeypatch, get_only)
    ref = order["reference"]
    first = reconcile_known_orders(ledger, reader(), [ref], NOW)
    assert first["recovered"] == 1
    expires = ledger.usage(A, NOW)["pro_until"]
    assert ledger.usage(A, NOW)["plan"] == "pro"
    second = reconcile_known_orders(ledger, reader(), [ref], NOW)
    assert second["already_settled"] == 1 and second["recovered"] == 0
    assert ledger.usage(A, NOW)["pro_until"] == expires
    assert ledger.usage(B, NOW)["plan"] == "free" and calls == ["GET"]
    with ledger._transaction() as db:
        assert db.execute("SELECT count(*) FROM sandbox_verified_callbacks").fetchone()[0] == 0


def test_skip_unclaimed_unbound_and_unknown_orders(ledger, monkeypatch):
    unclaimed = ledger.create_intent(A, "unclaimed-qa", "MVOLA", NOW)
    unbound = ledger.create_intent(A, "unbound-qa", "MVOLA", NOW)
    ledger.claim_sandbox_checkout(A, unbound["reference"], NOW)
    active = fixture(unclaimed["reference"], amount=QUOTE)
    ledger.bind_sandbox_readback(A, unclaimed["reference"], active)
    def no_http(_request):
        pytest.fail("Incomplete order must not reach the provider.")
    fake_client(monkeypatch, no_http)
    result = reconcile_known_orders(ledger, reader(), [
        unclaimed["reference"], unbound["reference"],
        "NB-00000000-0000-0000-0000-000000000000"], NOW)
    assert result["not_ready"] == 3
    assert ledger.usage(A, NOW)["plan"] == "free"


def test_pending_link_cannot_activate(ledger, monkeypatch):
    order, active = claimed(ledger)
    fake_client(monkeypatch, respond(active))
    result = reconcile_known_orders(ledger, reader(), [order["reference"]], NOW)
    assert result["not_paid"] == 1
    assert ledger.usage(A, NOW)["plan"] == "free"


def test_mismatch_cannot_activate(ledger, monkeypatch):
    order, active = claimed(ledger)
    _, rb = paid(order, active)
    fake_client(monkeypatch, respond({**rb, "amount": QUOTE + 1}))
    result = reconcile_known_orders(ledger, reader(), [order["reference"]], NOW)
    assert result["rejected"] == 1
    assert ledger.usage(A, NOW)["plan"] == "free"


def test_batch_stops_on_transient_provider_failure(ledger, monkeypatch):
    first, _ = claimed(ledger, key="first-qa")
    second, _ = claimed(ledger, owner=B, key="second-qa")
    calls = []
    def unavailable(request):
        calls.append(request.method)
        return httpx.Response(503, stream=httpx.ByteStream(b"{}"))
    fake_client(monkeypatch, unavailable)
    result = reconcile_known_orders(ledger, reader(),
                                    [first["reference"], second["reference"]], NOW)
    assert result["provider_unavailable"] == 1 and result["unprocessed"] == 1
    assert calls == ["GET"]
    assert ledger.usage(A, NOW)["plan"] == ledger.usage(B, NOW)["plan"] == "free"


@pytest.mark.parametrize("refs", [[], ["bad"], ["NB-00000000-0000-0000-0000-000000000000"] * 2,
                                 ["NB-00000000-0000-0000-0000-000000000000"] * 21])
def test_invalid_selection_is_rejected(ledger, refs):
    with pytest.raises(ValueError):
        reconcile_known_orders(ledger, reader(), refs, NOW)
