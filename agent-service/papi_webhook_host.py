"""Isolated hosted Sandbox receiver; explicit disabled provisioning state.

Only the health endpoint is reachable before credentials are provisioned.
Never mount the owner server or accept production payment mode.
"""
import json
import os


def create_app():
    mode = os.environ.get("NANOU_PAPI_WEBHOOK_HOST_MODE")
    if os.name != "posix" or os.geteuid() == 0:
        raise RuntimeError("Sandbox receiver requires non-root runtime.")
    if mode == "active":
        from papi_webhook_entrypoint import create_app as receiver
        app = receiver()
    elif mode == "disabled":
        app = None
    else:
        raise RuntimeError("Explicit sandbox host mode required.")

    async def hosted(scope, receive, send):
        if scope["type"] == "lifespan" and app is None:
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] == "http":
            if scope.get("path") == "/healthz" and scope.get("method") == "GET":
                code = 200
                body = b'{"mode":"active","sandbox":true}' if app is not None else b'{"mode":"disabled","sandbox":true}'
                if app is not None and hasattr(app, "qa"):
                    body = json.dumps({"mode": "active", "sandbox": True, "qa": app.qa}).encode()
            elif app is None:
                code, body = 503, b'{"ok":false}'
            else:
                return await app(scope, receive, send)
            await send({"type": "http.response.start", "status": code,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"cache-control", b"no-store")]})
            return await send({"type": "http.response.body", "body": body})
        if app is not None:
            return await app(scope, receive, send)

    return hosted
