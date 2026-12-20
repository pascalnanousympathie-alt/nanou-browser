"""Single, read-only gate for the free Preview. No login, polling, or message delivery."""
from datetime import datetime, timezone
import sys

import httpx

ENDPOINTS = {"qa":"https://nanou-browser-preprod-qa.onrender.com/healthz",
             "papi":"https://nanou-browser-papi-sandbox.onrender.com/healthz"}
CHECKS = ("tls_role","profile_batch","chromium","isolation","encrypted_roundtrip",
          "mcp_simulated_reconnect","web_wallet_fixture","mcp_grant_fixture","browser_queue")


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


def main():
    failure=False
    with httpx.Client(trust_env=False,follow_redirects=False,timeout=12) as http:
        for name,url in ENDPOINTS.items():
            try:
                with http.stream("GET",url,headers={"Accept-Encoding":"identity"}) as res:
                    if res.status_code!=200 or res.headers.get("content-encoding","identity")!="identity":
                        raise ValueError()
                    body=bytearray()
                    for chunk in res.iter_raw(chunk_size=4096):
                        if len(body)+len(chunk)>8192:
                            raise ValueError()
                        body.extend(chunk)
                    from papi_sandbox_readback import strict_json
                    label=check(name,strict_json(bytes(body)))
            except Exception:
                label="unavailable"
            print(datetime.now(timezone.utc).isoformat(),name,label)
            failure |= label not in ("restored","mobile_test_ok")
    return int(failure)


if __name__=="__main__":
    sys.exit(main())
