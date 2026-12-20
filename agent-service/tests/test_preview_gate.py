from ci.preview_gate import CHECKS, check


def test_gate_needs_evidence_and_detects_restart():
    result={"status":"ok","qa":dict(dict.fromkeys(CHECKS,"pass"),check="finished",profiles_completed=8,
                                     database_check="verified",restart="checkpoint_saved")}
    assert check("qa",result)=="awaiting_restart"
    result["qa"]["restart"]="restored_and_revoked"
    assert check("qa",result)=="restored"
    for key in CHECKS:
        bad={"status":"ok","qa":{**result["qa"],key:"blocked"}}
        assert check("qa",bad)=="incomplete"


def test_gate_rejects_live_merchant_and_incomplete_readback():
    result={"mode":"active","sandbox":True,"qa":{"recovery":"checked","shop":"verified_test",
        "direct":dict.fromkeys(("AIRTEL_MONEY","ORANGE_MONEY","MVOLA"),"SUCCESS")}}
    assert check("papi",result)=="mobile_test_ok"
    assert check("papi",dict(result,sandbox=False))=="wrong_mode"
    del result["qa"]["direct"]["MVOLA"]
    assert check("papi",result)=="review"


def test_free_gate_checks_only_qa_and_does_not_import_the_payment_client(monkeypatch):
    import builtins
    import json
    import httpx
    from ci import preview_gate

    seen = []
    real_client = httpx.Client
    original = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name.startswith("papi_"):
            raise AssertionError("Unexpected payment dependency")
        return original(name, *args, **kwargs)

    def respond(request):
        seen.append(str(request.url))
        reply = {
            "status": "ok",
            "qa": dict(dict.fromkeys(CHECKS, "pass"), check="finished", profiles_completed=8,
                       database_check="verified", restart="restored_and_revoked")
        }
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(reply).encode()))

    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(builtins, "__import__", guarded)
    assert preview_gate.main() == 0
    assert seen == [preview_gate.ENDPOINTS["qa"]]


def test_free_gate_needs_positive_free_and_lost_page_evidence():
    assert {"free_access", "lost_page_recovery"} <= set(CHECKS)
    assert not {"web_wallet_fixture", "mcp_grant_fixture"}.intersection(CHECKS)
    data = dict(dict.fromkeys(CHECKS, "pass"), check="finished", profiles_completed=8,
                database_check="verified", restart="restored_and_revoked")
    for field in ("free_access", "lost_page_recovery"):
        incomplete = data.copy()
        del incomplete[field]
        assert check("qa", {"status": "ok", "qa": incomplete}) == "incomplete"


def test_free_gate_rejects_duplicate_or_nonfinite_fields(monkeypatch, capsys):
    import httpx
    from ci import preview_gate

    real_client = httpx.Client
    for body in (b'{"status":"ok","qa":{},"qa":{}}', b'{"qa":{"profiles_completed":NaN}}'):
        def respond(request):
            return httpx.Response(200, stream=httpx.ByteStream(body))

        monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw))
        assert preview_gate.main() == 1
        assert capsys.readouterr().out.strip().endswith("qa unavailable")
