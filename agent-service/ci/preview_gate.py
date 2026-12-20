"""Single, read-only gate for the free Preview. No login, polling, or message delivery."""
from datetime import datetime, timezone
import json
import sys

import httpx

ENDPOINTS = {"qa":"https://nanou-browser-preprod-qa.onrender.com/healthz",
             "papi":"https://nanou-browser-papi-sandbox.onrender.com/healthz"}
CHECKS = ("tls_role","profile_batch","chromium","isolation","encrypted_roundtrip",
          "mcp_simulated_reconnect","free_access","browser_queue","lost_page_recovery")


def check(name, result):
    if not isinstance(result,dict) or not isinstance(result.get("qa"),dict):
        return "invalid"
    qa=result["qa"]
    if name=="qa":
        if result.get("status")!="ok" or qa.get("check")=="failed":
            return "failed"
        if qa.get("check")=="running":
            return "starting"
        if (qa.get("check")!="finished" or qa.get("database_check")!="verified"
                or qa.get("profiles_completed")!=8 or any(qa.get(k)!="pass" for k in CHECKS)):
            return "incomplete"
        return {"restored_and_revoked":"restored", "checkpoint_saved":"awaiting_restart"}.get(
            qa.get("restart"), "incomplete")
    if name=="papi":
        if result.get("sandbox") is not True or result.get("mode")!="active":
            return "wrong_mode"
        if qa.get("recovery")=="starting":
            return "starting"
        direct=qa.get("direct")
        if (qa.get("recovery") not in ("idle","checked") or qa.get("shop")!="verified_test"
                or not isinstance(direct,dict) or any(direct.get(k)!="SUCCESS" for k in
                                                    ("AIRTEL_MONEY","ORANGE_MONEY","MVOLA"))):
            return "review"
        return "mobile_test_ok"
    return "invalid"


def strict_health_json(raw):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("Duplicate health field.")
            obj[key] = value
        return obj

    def reject(_):
        raise ValueError("Non-finite health field.")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject)


def main(*, include_payment_sandbox=False):
    failure=False
    with httpx.Client(trust_env=False,follow_redirects=False,timeout=12) as http:
        targets = ("qa", "papi") if include_payment_sandbox else ("qa",)
        for name in targets:
            url = ENDPOINTS[name]
            try:
                with http.stream("GET",url,headers={"Accept-Encoding":"identity"}) as res:
                    if res.status_code!=200 or res.headers.get("content-encoding","identity")!="identity":
                        raise ValueError()
                    body=bytearray()
                    for chunk in res.iter_raw(chunk_size=4096):
                        if len(body)+len(chunk)>8192:
                            raise ValueError()
                        body.extend(chunk)
                    if name == "qa":
                        label = check(name, strict_health_json(bytes(body)))
                    else:
                        from papi_sandbox_readback import strict_json
                        label = check(name, strict_json(bytes(body)))
            except Exception:
                label="unavailable"
            print(datetime.now(timezone.utc).isoformat(),name,label)
            failure |= label != ("restored" if name == "qa" else "mobile_test_ok")
    return int(failure)


if __name__=="__main__":
    sys.exit(main())
