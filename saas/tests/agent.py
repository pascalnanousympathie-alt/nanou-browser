"""Offline client for the preserved agent. Never prints access headers or session IDs."""
import logging
logging.disable(logging.CRITICAL)
import os,sys,secrets,json,asyncio
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'agent-service'))
from starlette.testclient import TestClient
key=secrets.token_urlsafe(36)
os.environ["NANOU_AGENT_API_KEY"]=key
os.environ.update(NANOU_OAUTH_ISSUER='https://issuer.example.org',NANOU_OAUTH_RESOURCE='https://nanou.example.org/mcp',NANOU_OAUTH_JWKS_URL='https://issuer.example.org/jwks',NANOU_OAUTH_OWNER_SUB='qa',NANOU_OAUTH_CLIENT_ID='local',NANOU_OAUTH_SCOPE='browser')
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
    import jsonschema
    assert len({t['name'] for t in ts})==32
    matrix=['tool,parameters,missing_auth,invalid_auth,schema']
    for t in ts:
        name=t['name']
        schema=t['inputSchema']
        jsonschema.validators.validator_for(schema).check_schema(schema)
        assert schema['type']=='object'
        for auth in ('','Bearer invalid'):
            r=c.post('/mcp',headers={'Authorization':auth,'Accept':h['Accept']},json={'method':'tools/call','id':1,'jsonrpc':'2.0','params':{'name':name,'arguments':{}}})
            assert r.status_code==401,name
        matrix.append(','.join([name,' '.join(schema.get('properties',{})),'401','401','valid']))
    Path('MCP_MATRIX.csv').write_text('\n'.join(matrix)+'\n')
    print('PASS 32 schemas and 64 refusals')
    for path in ['/.well-known/oauth-protected-resource','/.well-known/oauth-protected-resource/mcp']:
        metadata=c.get(path)
        assert metadata.status_code==200
        assert metadata.json()['resource']==os.environ['NANOU_OAUTH_RESOURCE']
    print('PASS local OAuth discovery')
    if os.getenv('NANOU_QA_HTTPS'):
        def call(name,**args):
            r=rpc('tools/call',dict(name='browser_'+name,arguments=args))
            if name=='screenshot':
                assert r['content'][0]['type']=='image'
                return
            d=r.get('structuredContent') or json.loads(r['content'][0]['text'])
            if isinstance(d,dict) and 'error' in d:
                err=str(d['error'])
                print('Failed',name,next((x for x in ['blocked','Timeout','CERT','public','ERR_','connect','executable'] if x in err),'agent'))
                raise RuntimeError(name)
            print('PASS',name)
            return d
        url=os.environ['NANOU_QA_HTTPS']
        sid=call('session_create',url=url)['session_id']
        try:
            for n in ['session_status','snapshot','screenshot','tabs_list','form_controls']:
                call(n,session_id=sid)
            call('navigate',session_id=sid,url=url)
            call('reload',session_id=sid)
        finally:
            call('session_close',session_id=sid)
