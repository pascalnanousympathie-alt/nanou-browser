import {test} from "node:test";
import assert from "node:assert/strict";
import {createSnapshot,usageFromGraphQL,QUERY} from "./budget_preflight.mjs";
const account="ab".repeat(16);
const now=new Date("2026-12-13T06:00:00Z");
const analytics={data:{viewer:{accounts:[{
  aiInferenceAdaptiveGroups:[{sum:{totalNeurons:0.222122460603714}}],
  browserRenderingBrowserTimeUsageAdaptiveGroups:[],
  workersInvocationsAdaptive:[{sum:{requests:20}}]
}]}},errors:null};
const plan={account,tier:"free",resolved:true,source:"verified_dashboard",verified_at:"2026-12-13T05:55:00Z"};
const fixture={account,plan,analytics,queriedDay:"2026-12-13",now};
test("fixed UTC day aggregate and account-bound fresh plan evidence",()=>{
  const s=createSnapshot(fixture);
  assert.equal(s.plan,"free");
  assert.equal(s.ai_neurons,0.222122460603714);
  assert.equal(s.workers_requests,20);
  assert.equal(s.browser_ms,0);
  assert.match(QUERY,/date_geq:\$day,date_leq:\$day/);
});
test("unknown/paid, wrong account, stale/future plan and UTC rollover fail closed",()=>{
  for(const p of [null,[],{}, {...plan,tier:"paid"},{...plan,resolved:false},{...plan,account:"cd".repeat(16)},{...plan,verified_at:"2026-12-11T06:00:00Z"},{...plan,verified_at:"2026-12-14T00:00:00Z"},{...plan,source:"guess"}]){
    assert.throws(()=>createSnapshot({...fixture,plan:p}));
  }
  assert.throws(()=>createSnapshot({...fixture,queriedDay:"2026-12-12"}));
});
test("partial, malformed or failed analytics cannot establish a budget observation",()=>{
  for(const r of [null,{errors:[{message:"test"}]}, {...analytics,errors:[{message:"partial"}]},{data:{viewer:{accounts:[]}}},{data:{viewer:{accounts:[{}]}}}]){
    assert.throws(()=>usageFromGraphQL(r));
  }
  for(const value of [-1,NaN,Infinity,"0",null,undefined]){
    const r=structuredClone(analytics);
    r.data.viewer.accounts[0].aiInferenceAdaptiveGroups=[{sum:{totalNeurons:value}}];
    assert.throws(()=>usageFromGraphQL(r));
  }
});

test("Agent Lee attestation is explicit, time-bounded and never inferred from entitlements",()=>{
  const s=createSnapshot({...fixture,plan:{...plan,source:"agent_lee_attested"}});
  assert.equal(s.plan_source,"agent_lee_attested");
  assert.equal(s.plan_verified_at,new Date(plan.verified_at).toISOString());
  assert.throws(()=>createSnapshot({...fixture,plan:{tier:"free",resolved:true,capabilities:[]}}));
});
