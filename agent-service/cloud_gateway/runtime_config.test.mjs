import {test} from "node:test";
import assert from "node:assert/strict";
import {dedicatedDsn,gatewayBindings} from "./runtime_config.mjs";
import {createHandler} from "./handler.mjs";
import {runGatewaySmoke,isFixedSmokePayload,runGatewayBrowserSmoke,isFixedBrowserSmokePayload} from "./runtime_smoke.mjs";
const base="postgresql://nanou_cloud_gateway_runtime:fixture@ep-example.neon.tech/nanou_browser_sandbox_cloud?sslmode=require";
test("only the intended API-managed runtime or publisher TLS DSN",()=>{
  assert.equal(dedicatedDsn(base,"nanou_cloud_gateway_runtime"),base);
  for(const d of [base.replace("_runtime:","_owner:"),base.replace("sslmode=require","sslmode=disable"),base.replace("ep-example.neon.tech","neon.tech.example.org"),base.replace("_cloud?","_test?"),base+"&options=unsafe",base+"&sslmode=require",base.replace(":fixture@",":@")]){
    assert.throws(()=>dedicatedDsn(d,"nanou_cloud_gateway_runtime"));
  }
  assert.throws(()=>dedicatedDsn(base,"nanou_cloud_budget_publisher"));
});
test("explicit native binding or cf-generated export, no arbitrary destination",()=>{
  const workflow={create:()=>{}};
  assert.equal(gatewayBindings({NanouProbeWorkflow:workflow}).PROBE_WORKFLOW,workflow);
  assert.equal(gatewayBindings({}, {exports:{NanouProbeWorkflow:workflow}}).PROBE_WORKFLOW,workflow);
  assert.equal(gatewayBindings({}).PROBE_WORKFLOW,undefined);
});
test("private smoke exercises bad auth, valid AI, replay and fixed workflow",async()=>{
  const bindings={NANOU_FREE_PLAN_VERIFIED:"true",NANOU_GATEWAY_SECRET:"ab".repeat(32)};
  const seen=new Set(),calls=[];
  const handler=createHandler({reserve:(_,p)=>{
    if(seen.has(p.request_id))return "duplicate";
    seen.add(p.request_id);return "reserved";
  },execute:(_,p)=>{
    calls.push(p.operation);
    return p.operation==="ai"?{passed:true}:{accepted:true};
  },now:()=>100});
  const args={handler:r=>handler(r,bindings),bindings,instanceId:"11111111-1111-4111-8111-111111111111",now:()=>100};
  const r=await runGatewaySmoke(args);
  assert.equal(r.passed,true);
  assert.equal(r.duplicate_status,409);
  assert.deepEqual(calls,["ai","workflow"]);
  const retry=await runGatewaySmoke(args);
  assert.equal(retry.passed,false);
  assert.equal(retry.ai_status,409);
  assert.deepEqual(calls,["ai","workflow"]);
  await assert.rejects(runGatewaySmoke({...args,bindings:{...bindings,NANOU_FREE_PLAN_VERIFIED:"false"}}));
});

test("REST string payload and native binding payload have the same fixed contract",()=>{
  assert.equal(isFixedSmokePayload('{"version":1}'),true);
  assert.equal(isFixedSmokePayload({version:1}),true);
  for(const value of [undefined,null,[],{},1,'1','{"version":2}','{"version":1,"other":true}',{version:1,other:true},'{"version":1,"version":1}']){
    assert.equal(isFixedSmokePayload(value),false);
  }
});

test("private browser-only smoke: exact payload, disabled gate, single reservation, replay",async()=>{
  assert.equal(isFixedBrowserSmokePayload('{"version":1,"operation":"browser"}'),true);
  assert.equal(isFixedBrowserSmokePayload({version:1,operation:"browser"}),true);
  for(const p of [null,{version:1},{version:1,operation:"ai"},{version:1,operation:"browser",url:"https://example.org"}])
    assert.equal(isFixedBrowserSmokePayload(p),false);
  const bindings={NANOU_FREE_PLAN_VERIFIED:"true",NANOU_BROWSER_PROBE_ENABLED:"true",NANOU_GATEWAY_SECRET:"ab".repeat(32)};
  const seen=new Set();let executed=0;
  const handler=createHandler({reserve:(_,p)=>{if(seen.has(p.request_id))return "duplicate";seen.add(p.request_id);return "reserved";},
    execute:(_,p)=>{assert.equal(p.operation,"browser");executed++;return {passed:true,fixture:"nanou-cloud-sandbox",png_bytes:128};},now:()=>100});
  const args={handler:r=>handler(r,bindings),bindings,instanceId:"11111111-1111-4111-8111-111111111111",now:()=>100};
  await assert.rejects(runGatewayBrowserSmoke({...args,bindings:{...bindings,NANOU_BROWSER_PROBE_ENABLED:"false"}}));
  assert.deepEqual(await runGatewayBrowserSmoke(args),{passed:true,browser_status:200,png_bytes:128});
  assert.deepEqual(await runGatewayBrowserSmoke(args),{passed:false,browser_status:409});
  assert.equal(executed,1);
});
