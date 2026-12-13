import {test} from "node:test";
import assert from "node:assert/strict";
import {createHandler,signedHeaders,workflowId} from "./handler.mjs";
import {executeProbe,MODEL} from "./providers.mjs";
const secret="1a".repeat(32),account="ab".repeat(32),other="cd".repeat(32),now=1797138000;
const env={NANOU_FREE_PLAN_VERIFIED:"true",NANOU_GATEWAY_SECRET:secret};
const args=(op="ai",more={})=>({account,issued_at:now,operation:op,request_id:crypto.randomUUID(),target:null,...more});
async function request(p,overrides={}){
  const body=JSON.stringify(p);
  return new Request("https://sandbox.example/v1/probe",{method:"POST",body,headers:{...await signedHeaders(secret,body),...overrides}});
}
test("closed by default; unauthenticated health reveals no secrets",async()=>{
  const f=createHandler({reserve:()=>assert.fail(),execute:()=>assert.fail(),now:()=>now});
  assert.equal((await f(await request(args()),{})).status,503);
  const r=await f(new Request("https://sandbox.example/healthz"),{NANOU_GATEWAY_SECRET:secret});
  assert.deepEqual(await r.json(),{service:"nanou-cloud-sandbox",mode:"synthetic",enabled:false});
});
test("auth and exact contract reject tampering, old requests and arbitrary URLs",async()=>{
  const f=createHandler({reserve:()=>assert.fail(),execute:()=>assert.fail(),now:()=>now});
  assert.equal((await f(await request(args(),{"X-Nanou-Signature":"00".repeat(32)}),env)).status,401);
  for(const p of [args("ai",{issued_at:now-46}),args("shell"),args("ai",{url:"https://example.org"}),args("browser",{target:crypto.randomUUID()}),args("ai",{account:"other"}),args("workflow_status"),args("ai",{account:"a".repeat(2048)})]){
    assert.equal((await f(await request(p),env)).status,400);
  }
});
test("admission precedes provider, duplicate and quota fail closed",async()=>{
  const seen=new Set();let calls=0;
  const f=createHandler({reserve:async(_,p)=>{
    const k=p.account+p.request_id;
    if(seen.has(k))return "duplicate";
    if(seen.size>=1)return "quota";
    seen.add(k);return "reserved";
  },execute:async(_,p)=>{assert.ok(seen.has(p.account+p.request_id));calls++;return {passed:true};},now:()=>now});
  const p=args();
  assert.equal((await f(await request(p),env)).status,200);
  assert.equal((await f(await request(p),env)).status,409);
  assert.equal((await f(await request(args("ai",{account:other})),env)).status,429);
  assert.equal(calls,1);
});
test("database and provider failures do not retry",async()=>{
  let calls=0;
  const a=createHandler({reserve:()=>{throw Error("private detail")},execute:()=>assert.fail(),now:()=>now});
  const r=await a(await request(args()),env);
  assert.equal(r.status,503);assert.ok(!(await r.text()).includes("private detail"));
  const b=createHandler({reserve:()=>"reserved",execute:()=>{calls++;throw Error("private detail")},now:()=>now});
  assert.equal((await b(await request(args()),env)).status,502);assert.equal(calls,1);
});
test("fixed AI and workflow binding contracts",async()=>{
  const p=args("ai");let ai=0,created=0;
  const bindings={AI:{run:async(model,input)=>{assert.equal(model,MODEL);assert.equal(input.max_tokens,8);ai++;return {response:"OK"};}},
    PROBE_WORKFLOW:{create:async(o)=>{created++;assert.equal(o.id,workflowId(p.account,p.request_id));return {id:o.id};},get:async()=>({status:async()=>({status:"complete",output:"never expose raw output"})})}};
  assert.deepEqual(await executeProbe(bindings,p),{passed:true,model:MODEL});
  assert.deepEqual(await executeProbe(bindings,{...p,operation:"workflow"}),{accepted:true});
  assert.deepEqual(await executeProbe(bindings,{...p,operation:"workflow_status",target:p.request_id}),{status:"complete"});
  assert.equal(ai,1);assert.equal(created,1);
  assert.notEqual(workflowId(account,p.request_id),workflowId(other,p.request_id));
});
test("browser uses one-shot native binding; validates bounded PNG and no URL",async()=>{
  let calls=0;
  const provider={quickAction:async(action,options)=>{
    calls++;assert.equal(action,"screenshot");assert.equal(options.setJavaScriptEnabled,false);
    assert.ok(options.html.includes("Nanou browser probe"));assert.equal(options.url,undefined);
    assert.deepEqual(options.rejectRequestPattern,[".*"]);
    return new Response(Uint8Array.from([137,80,78,71,13,10,26,10]),{headers:{"Content-Type":"image/png"}});
  }};
  assert.equal((await executeProbe({BROWSER:provider},args("browser"))).passed,true);
  assert.equal(calls,1);
  provider.quickAction=async()=>new Response("invalid",{headers:{"Content-Type":"image/png"}});
  await assert.rejects(executeProbe({BROWSER:provider},args("browser")));
  provider.quickAction=async()=>new Response(new Uint8Array(512*1024+1),{headers:{"Content-Type":"image/png"}});
  await assert.rejects(executeProbe({BROWSER:provider},args("browser")));
});

test("browser is disabled before reservation and budget evidence is fail closed",async()=>{
  let calls=0;
  const f=createHandler({reserve:()=>{calls++;return "budget_unverified";},execute:()=>assert.fail(),now:()=>now});
  assert.equal((await f(await request(args("browser")),env)).status,503);
  assert.equal(calls,0);
  const response=await f(await request(args()),env);
  assert.equal(response.status,503);
  assert.match((await response.json()).error,/Budget evidence/);
  assert.equal(calls,1);
  assert.equal((await f(await request(args("browser")),{...env,NANOU_BROWSER_PROBE_ENABLED:"true"})).status,503);
  assert.equal(calls,2);
});

test("active Llama fast model and strict bounded diagnostic response",async()=>{
  assert.equal(MODEL,"@cf/meta/llama-3.1-8b-instruct-fast");
  for(const response of ["OK","OK."]){
    const r=await executeProbe({AI:{run:async(model,input)=>{
      assert.equal(model,MODEL);assert.equal(input.max_tokens,8);return {response};
    }}},args("ai"));
    assert.deepEqual(r,{passed:true,model:MODEL});
  }
  await assert.rejects(executeProbe({AI:{run:async()=>({response:"OK and more"})}},args("ai")));
});
