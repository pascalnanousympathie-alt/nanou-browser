import {test} from "node:test";
import assert from "node:assert/strict";
import {readAnalytics,refreshBudget} from "./budget_refresh.mjs";
const account="ab".repeat(16), now=new Date("2026-12-13T07:40:00Z");
const plan={account,tier:"free",resolved:true,source:"agent_lee_attested",verified_at:"2026-12-13T07:34:53.743Z"};
const analytics={errors:null,data:{viewer:{accounts:[{
  workersInvocationsAdaptive:[{sum:{requests:2}}],
  aiInferenceAdaptiveGroups:[{sum:{totalNeurons:0.222}}],
  browserRenderingBrowserTimeUsageAdaptiveGroups:[]
}]}}};
test("fresh on-demand publication retains original attestation",async()=>{
  let calls=0;
  const r=await refreshBudget({account,plan,clock:()=>now,read:async p=>{
    calls++;assert.deepEqual(p,{account,day:"2026-12-13"});return analytics;
  },publish:async s=>{
    calls++;assert.equal(s.plan_verified_at,plan.verified_at);assert.equal(s.ai_neurons,0.222);
    return "published";
  }});
  assert.equal(r.published,true);assert.equal(calls,2);
});
test("stale, missing plan or failed Analytics never publishes",async()=>{
  for(const p of [null,{...plan,verified_at:"2026-12-11T07:34:53.743Z"}]){
    await assert.rejects(refreshBudget({account,plan:p,clock:()=>now,read:()=>assert.fail(),publish:()=>assert.fail()}));
  }
  await assert.rejects(refreshBudget({account,plan,clock:()=>now,read:async()=>({errors:[{message:"bad"}]}),publish:()=>assert.fail()}));
  await assert.rejects(refreshBudget({account,plan,clock:()=>now,read:async()=>analytics,publish:async()=>"invalid_or_stale"}));
});
test("only official GraphQL host, bounded response, no redirects",async()=>{
  const token="synthetic_test_token_only";
  const r=await readAnalytics({account,day:"2026-12-13",token,fetcher:async(url,o)=>{
    assert.equal(url,"https://api.cloudflare.com/client/v4/graphql");
    assert.equal(o.redirect,"error");assert.equal(o.headers.Authorization,"Bearer "+token);
    return new Response(JSON.stringify(analytics));
  }});
  assert.deepEqual(r,analytics);
  await assert.rejects(readAnalytics({account,day:"2026-12-13",token,fetcher:async()=>new Response("x".repeat(65537))}));
  await assert.rejects(readAnalytics({account,day:"2026-12-13",token,fetcher:async()=>new Response("denied",{status:403})}));
});
