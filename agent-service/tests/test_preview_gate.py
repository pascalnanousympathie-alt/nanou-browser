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
