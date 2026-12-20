from datetime import timedelta
import os
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

import pytest

from commercial_store import account_id
from postgres_sandbox import PostgresSandboxLedger
from sandbox_account import install, dashboard
from sepolia_receipts import CHAIN, CONTRACTS, TRANSFER, quote, reconcile
from tenant_policy import TenantContext
from test_commercial_store import A, B, NOW, ledger

a,b=TenantContext(A),TenantContext(B)
DEST="0x"+"11"*20
SENDER="0x"+"22"*20
TX="0x"+"12"*32
BLOCK="0x"+"ab"*32
UNITS=500000


def payments(asset, dest=DEST):
    contract=CONTRACTS[asset]
    movement={"address":contract, "topics":[TRANSFER,"0x"+SENDER[2:].zfill(64),"0x"+dest[2:].zfill(64)],
              "blockHash":BLOCK,"transactionHash":TX,"removed":False,"data":f"0x{UNITS:064x}"}
    tx={"blockHash":BLOCK,"blockNumber":"0x100","hash":TX,"to":contract or dest,
        "from":SENDER,"value":"0x0" if contract else hex(UNITS),"input":"0x","chainId":hex(CHAIN)}
    receipt={"status":"0x1","blockHash":BLOCK,"blockNumber":"0x100","transactionHash":TX,
             "logs":[movement] if contract else []}
    block={"hash":BLOCK,"number":"0x100","transactions":[TX],"timestamp":hex(int(NOW.timestamp())+1)}
    state={"eth_chainId":hex(CHAIN),"eth_getTransactionByHash":tx,
           "eth_getTransactionReceipt":receipt,"eth_getBlockByNumber":block,"final":{"number":"0x101"}}
    def rpc(method,args):
        return state["final" if method=="eth_getBlockByNumber" and args[0]=="finalized" else method]
    return rpc,state


def issue(db,actor,asset,dest=DEST):
    return quote(db,actor,asset,NOW,reserve=lambda *_:(CHAIN,dest,UNITS))["invoice"]


@pytest.mark.parametrize("asset",list(CONTRACTS))
def test_finalized_payment_only_once(ledger,asset):
    install(ledger)
    invoice=issue(ledger,a,asset)
    rpc,state=payments(asset)
    with pytest.raises(ValueError):
        reconcile(ledger,b,invoice,TX,NOW,rpc=rpc)
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(lambda _:reconcile(ledger,a,invoice,TX,NOW+timedelta(minutes=16),rpc=rpc),
                            range(4)))==1
    assert ledger.usage(A,NOW+timedelta(hours=1))["plan"]=="pro"
    assert dashboard(ledger,b,NOW)["testnet"]==[]
    assert dashboard(ledger,a,NOW)["testnet"][0]["status"]=="confirmed_testnet"
    assert ledger.usage(A,NOW+timedelta(days=31))["plan"]=="free"


@pytest.mark.parametrize("key,bad", [
    ("chain","0x1"),("status","0x0"),("final","0xff"),("hash","0x"+"ef"*32),("late",900),
    ("late",-1),("log","0x"+"77"*20),("removed",True),("amount","0x01"),("sender",DEST)])
def test_invalid_transfer_never_grants(ledger,key,bad):
    install(ledger)
    inv=issue(ledger,a,"USDC")
    rpc,s=payments("USDC")
    receipt=s["eth_getTransactionReceipt"]
    log=receipt["logs"][0]
    updates={"chain":(s,"eth_chainId"),"status":(receipt,"status"),"final":(s["final"],"number"),
             "hash":(receipt,"blockHash"),"late":(s["eth_getBlockByNumber"],"timestamp"),
             "log":(log,"address"),"removed":(log,"removed"),"amount":(log,"data"),
             "sender":(s["eth_getTransactionByHash"],"from")}
    obj,index=updates[key]
    obj[index]=hex(int(NOW.timestamp())+bad) if key=="late" else bad
    with pytest.raises(ValueError):
        reconcile(ledger,a,inv,TX,NOW+timedelta(minutes=18),rpc=rpc)
    assert ledger.usage(A,NOW)["plan"]=="free"


@pytest.mark.skipif(not os.getenv("NANOU_TEST_POSTGRES_DSN"), reason="isolated postgres required")
def test_postgres_replay_across_accounts():
    db=PostgresSandboxLedger(os.environ["NANOU_TEST_POSTGRES_DSN"],pro_price_mga=300)
    install(db)
    one,two=[TenantContext(account_id("https://sepolia.invalid/",str(uuid4()))) for _ in range(2)]
    inv=issue(db,one,"ETH")
    rpc,_=payments("ETH")
    assert reconcile(db,one,inv,TX,NOW+timedelta(seconds=3),rpc=rpc)
    other="0x"+"33"*20
    inv2=issue(db,two,"ETH",other)
    another,_=payments("ETH",other)
    with pytest.raises(ValueError):
        reconcile(db,two,inv2,TX,NOW+timedelta(seconds=4),rpc=another)
    assert db.usage(two.account,NOW)["plan"]=="free"


def test_trusted_read_only_adapter(monkeypatch):
    from sepolia_receipts import ReadOnlySepolia
    import json
    import httpx
    from test_papi_readback import fake_client
    rpc=ReadOnlySepolia("https://sepolia.example.org")
    with pytest.raises(ValueError):
        ReadOnlySepolia("http://sepolia.example.org")
    with pytest.raises(ValueError):
        rpc("eth_sendTransaction",[{}])
    def handler(request):
        assert request.url.host=="sepolia.example.org"
        assert json.loads(request.content)["method"]=="eth_chainId"
        return httpx.Response(200,headers={"content-type":"application/json"},
            stream=httpx.ByteStream(b'{"id":1,"jsonrpc":"2.0","result":"0xaa36a7"}'))
    fake_client(monkeypatch,handler)
    assert rpc("eth_chainId",[])=="0xaa36a7"
