"""Offline client for the preserved agent. Never prints access headers or session IDs."""
import logging
logging.disable(logging.CRITICAL)
import os,sys,secrets,json,asyncio
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'agent-service'))
from starlette.testclient import TestClient
key=secrets.token_urlsafe(36)
os.environ["NANOU_AGENT_API_KEY"]=key
import server
with TestClient(server.app,raise_server_exceptions=True) as c:
    for k in ['','invalid']:
        assert c.post('/mcp',headers={'Authorization':'Bearer '+k},json={}).status_code==401
    print("PASS auth missing / wrong")
    h={'Authorization':'Bearer '+key,'Accept':'application/json, text/event-stream'}
    def rpc(m,p={},note=False):
        b={'method':m,'jsonrpc':'2.0','params':p}
        if not note:b['id']=secrets.randbelow(100000)
        r=c.post('/mcp',headers=h,json=b)
        if note:assert r.status_code in (200,202);return
        assert r.status_code==200,r.status_code
        if 'mcp-session-id' in r.headers:h['mcp-session-id']=r.headers['mcp-session-id']
        d=json.loads(next((s[6:] for s in r.text.splitlines() if s.startswith('data: ')),r.text))
        assert 'result' in d and not d['result'].get('isError'),m
        print("PASS",m)
        return d['result']
    rpc('initialize',dict(protocolVersion='2025-06-18',capabilities={},clientInfo=dict(name='nanou-qa',version='1')))
    rpc('notifications/initialized',note=True)
    ts=rpc('tools/list')['tools']
    print('Tools',len(ts));assert 'browser_session_create' in [t['name'] for t in ts]
    assert server.MCP_APP_URI in [r['uri'] for r in rpc('resources/list')['resources']]
    assert 'html' in rpc('resources/read',{'uri':server.MCP_APP_URI})['contents'][0]['text'].lower()
    assert 'ready' in str(rpc('tools/call',dict(name='browser_open_ui',arguments={})))
