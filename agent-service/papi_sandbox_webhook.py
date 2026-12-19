"""Standalone ASGI webhook candidate for an isolated sandbox only.

No merchant key, raw payload, token or signature is logged or returned.
This app is not mounted on the owner or public hosted MCP service.
"""
import asyncio
from datetime import datetime, timezone
import re

from papi_sandbox_readback import PapiReadbackUnavailable, PapiSandboxReadback
from papi_sandbox_signature import MAX_CALLBACK_BYTES, process_signed_callback


def create_sandbox_webhook(ledger, api_key, signing_secret, *,
                           sandbox_shop_verified=False, clock=None, direct_qa=False):
    if not isinstance(signing_secret, str) or not re.fullmatch(r"pwhsec_[a-f0-9]{64}", signing_secret):
        raise ValueError("Dedicated sandbox signing secret required.")
    readback = PapiSandboxReadback(api_key, sandbox_shop_verified=sandbox_shop_verified)
    clock = clock or (lambda: datetime.now(timezone.utc))

    async def reply(send, code, body):
        await send({"type": "http.response.start", "status": code,
                    "headers": [(b"content-type", b"application/json"),
                                (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": body})

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] != "http":
            return
        direct = direct_qa and scope.get("path") == "/sandbox/papi/direct-notify"
        if (not direct and scope.get("path") != "/sandbox/papi/notify") or scope.get("method") != "POST":
            return await reply(send, 404, b'{"ok":false}')
        headers = scope.get("headers", [])
        sigs = [v for k, v in headers if k.lower() == b"x-papi-signature"]
        types = [v for k, v in headers if k.lower() == b"content-type"]
        if len(sigs) != 1 or len(sigs[0]) > 160 or len(types) != 1:
            return await reply(send, 400, b'{"ok":false}')
        if types[0].split(b";")[0].strip().lower() != b"application/json":
            return await reply(send, 415, b'{"ok":false}')
        lengths = [v for k, v in headers if k.lower() == b"content-length"]
        if len(lengths) > 1 or (lengths and (
                not lengths[0].isdigit() or len(lengths[0]) > 5
                or int(lengths[0]) > MAX_CALLBACK_BYTES)):
            return await reply(send, 413, b'{"ok":false}')
        body = bytearray()
        try:
            async with asyncio.timeout(10):
                while True:
                    msg = await receive()
                    if msg["type"] == "http.disconnect":
                        return
                    chunk = msg.get("body", b"")
                    if len(body) + len(chunk) > MAX_CALLBACK_BYTES:
                        return await reply(send, 413, b'{"ok":false}')
                    body.extend(chunk)
                    if not msg.get("more_body", False):
                        break
        except TimeoutError:
            return await reply(send, 408, b'{"ok":false}')
        try:
            signature = sigs[0].decode("ascii")
            if direct:
                from papi_direct_qa import signed
                await asyncio.to_thread(signed, ledger, readback, api_key, bytes(body),
                                        signature, signing_secret, clock())
            else:
                await asyncio.to_thread(process_signed_callback, ledger, bytes(body),
                                        signature, signing_secret, clock(), readback)
        except PapiReadbackUnavailable:
            return await reply(send, 503, b'{"ok":false}')
        except (ValueError, UnicodeError):
            return await reply(send, 400, b'{"ok":false}')
        except Exception:
            # Provider outages or DB failures must not acknowledge settlement.
            return await reply(send, 503, b'{"ok":false}')
        return await reply(send, 200, b'{"ok":true}')

    return app
