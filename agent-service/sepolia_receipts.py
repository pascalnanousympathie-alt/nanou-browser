"""Receive-only Sepolia test invoices. No wallet secrets, signatures or sending.

An operator-supplied issuer must reserve one fresh unused test address per
invoice. Never reuse a deposit address. No customer RPC or price arguments.
"""
import re
from uuid import uuid4

from commercial_store import _time
from sandbox_account import PERIOD, owner_of

CHAIN = 11155111
CONTRACTS = {"ETH": None,
             "USDC": "0x1c7d4b196cb0c7b01d743fbc6116a902379c7238",
             "EURC": "0x08210f9170f89ab7658f0b5e3ff39b0e03c594d4"}
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
ADDRESS = re.compile(r"0x[0-9a-f]{40}")
HASH = re.compile(r"0x[0-9a-f]{64}")


def quote(ledger, ctx, asset, now, *, reserve):
    owner = owner_of(ctx)
    if asset not in CONTRACTS:
        raise ValueError("Unsupported test asset.")
    invoice = str(uuid4())
    stamp, _ = _time(now)
    chain, address, units = reserve(invoice, asset)
    if (chain != CHAIN or not isinstance(address, str) or not ADDRESS.fullmatch(address)
            or int(address, 16) <= 65535 or address in CONTRACTS.values()
            or type(units) is not int or not 0 < units < 2**63):
        raise ValueError("Invalid test quote.")
    with ledger._transaction() as db:
        ledger._ensure_account(db, owner)
        db.execute("""INSERT INTO sandbox_testnet(invoice,account_id,asset,recipient,units,
            created_at,expires_at) VALUES(?,?,?,?,?,?,?)""",
                   (invoice, owner, asset, address, units, stamp, stamp+900))
    return {"invoice": invoice, "chain": CHAIN, "recipient": address, "asset": asset,
            "contract": CONTRACTS[asset], "units": str(units), "expires_at": stamp+900, "testnet": True}


def quantity(s):
    if not isinstance(s, str) or not re.fullmatch(r"0x(?:0|[1-9a-f][0-9a-f]{0,63})", s):
        raise ValueError("Invalid RPC quantity.")
    return int(s, 16)


def verify_payment(quote, txid, rpc):
    """rpc is the server's trusted provider, never an injected wallet response."""
    if quantity(rpc("eth_chainId", [])) != CHAIN:
        raise ValueError("Not Sepolia.")
    tx = rpc("eth_getTransactionByHash", [txid])
    receipt = rpc("eth_getTransactionReceipt", [txid])
    if not tx or not receipt:
        raise ValueError("Unconfirmed transaction.")
    height = receipt["blockNumber"]
    block = rpc("eth_getBlockByNumber", [height, False])
    finalized = rpc("eth_getBlockByNumber", ["finalized", False])
    if (not block or not finalized or quantity(receipt["status"]) != 1
            or quantity(tx["chainId"]) != CHAIN or tx["hash"] != txid
            or receipt["transactionHash"] != txid or tx["blockNumber"] != height
            or block["number"] != height or not HASH.fullmatch(block["hash"])
            or not (receipt["blockHash"] == tx["blockHash"] == block["hash"])
            or txid not in block["transactions"] or quantity(height) > quantity(finalized["number"])
            or not quote["created_at"] <= quantity(block["timestamp"]) < quote["expires_at"]):
        raise ValueError("Test payment not final or outside invoice window.")
    amount, to = quote["units"], quote["recipient"]
    contract = CONTRACTS[quote["asset"]]
    if tx.get("from") == to:
        raise ValueError("Self-transfer refused.")
    if not contract:
        if tx["to"] != to or quantity(tx["value"]) != amount or tx["input"] != "0x":
            raise ValueError("Native payment mismatch.")
    else:
        sender = tx["from"]
        if (not ADDRESS.fullmatch(sender) or sender == to or tx["to"] != contract
                or quantity(tx["value"]) != 0):
            raise ValueError("Token transaction mismatch.")
        topics = [TRANSFER, "0x" + sender[2:].zfill(64), "0x" + to[2:].zfill(64)]
        transfers = [item for item in receipt["logs"]
                     if item["address"] == contract and item["topics"][:1] == [TRANSFER]]
        if (len(transfers) != 1 or transfers[0]["topics"] != topics
                or transfers[0].get("removed") is not False or transfers[0]["data"] != f"0x{amount:064x}"
                or transfers[0]["transactionHash"] != txid or transfers[0]["blockHash"] != block["hash"]):
            raise ValueError("Token receipt mismatch.")


def reconcile(ledger, ctx, invoice, txid, now, *, rpc):
    owner = owner_of(ctx)
    stamp, _ = _time(now)
    def lookup(db):
        row = db.execute("SELECT * FROM sandbox_testnet WHERE invoice=? AND account_id=?",
                         (invoice, owner)).fetchone()
        if not row or (row["txid"] is not None and row["txid"] != txid):
            raise ValueError("Invoice unavailable.")
        return dict(row)
    if not isinstance(txid, str) or not HASH.fullmatch(txid):
        raise ValueError("Invalid transaction id.")
    with ledger._transaction() as db:
        first = lookup(db)
        if first["txid"]:
            return False
    verify_payment(first, txid, rpc)
    with ledger._transaction() as db:
        current = lookup(db)
        if current["txid"]:
            return False
        if current != first or db.execute("SELECT 1 FROM sandbox_testnet WHERE txid=?", (txid,)).fetchone():
            raise ValueError("Test payment already assigned or changed.")
        db.execute("UPDATE sandbox_testnet SET txid=?,settled_at=? WHERE invoice=? AND account_id=?",
                   (txid, stamp, invoice, owner))
        end = db.execute("SELECT sandbox_pro_until FROM accounts WHERE account_id=?", (owner,)).fetchone()[0]
        db.execute("UPDATE accounts SET sandbox_pro_until=? WHERE account_id=?",
                   (max(stamp, end)+PERIOD, owner))
        return True


class ReadOnlySepolia:
    """Pass a trusted, operator-owned HTTPS origin at provisioning only.

    No wallet authority, node credentials, arbitrary RPC functions or redirects.
    A public RPC endpoint is a trust dependency, not a customer-supplied URL.
    """
    def __init__(self, origin):
        from urllib.parse import urlsplit
        parsed = urlsplit(origin)
        if (not parsed.hostname or origin != "https://" + parsed.hostname or
                not re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}", parsed.hostname)):
            raise ValueError("Expected a configured HTTPS RPC origin.")
        self._url = origin + "/"

    def __call__(self, method, args):
        import httpx
        from papi_sandbox_readback import strict_json

        valid = ((method == "eth_chainId" and args == []) or
                 (method in ("eth_getTransactionByHash","eth_getTransactionReceipt")
                  and len(args) == 1 and HASH.fullmatch(args[0])) or
                 (method == "eth_getBlockByNumber" and len(args) == 2 and args[1] is False
                  and (args[0] == "finalized" or quantity(args[0]) >= 0)))
        if not valid:
            raise ValueError("Read-only RPC method required.")
        message = {"jsonrpc":"2.0","method":method,"params":args,"id":1}
        with httpx.Client(timeout=5, follow_redirects=False, trust_env=False) as client:
            with client.stream("POST", self._url, json=message, headers={"Accept-Encoding":"identity"}) as res:
                if (res.status_code != 200 or res.headers.get("content-type","").split(";")[0]
                        != "application/json" or res.headers.get("content-encoding","identity") != "identity"):
                    raise ValueError("Unexpected RPC response.")
                raw = bytearray()
                for block in res.iter_raw(chunk_size=8192):
                    if len(raw)+len(block)>1048576:
                        raise ValueError("Oversized RPC response.")
                    raw.extend(block)
        reply = strict_json(bytes(raw))
        if (not isinstance(reply,dict) or reply.get("jsonrpc") != "2.0" or type(reply.get("id")) is not int
                or reply["id"] != 1 or "error" in reply or not isinstance(reply.get("result"),(str,dict))):
            raise ValueError("No confirmed RPC result.")
        return reply["result"]
