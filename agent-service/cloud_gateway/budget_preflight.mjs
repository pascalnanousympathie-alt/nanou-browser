// Read-only control-plane helper. No account-wide API token in the Worker.
// A caller may use the same query through the existing Cloudflare MCP.
export const QUERY="query($id:string!,$day:Date!){viewer{accounts(filter:{accountTag:$id}){aiInferenceAdaptiveGroups(limit:1,filter:{date_geq:$day,date_leq:$day}){sum{totalNeurons}} browserRenderingBrowserTimeUsageAdaptiveGroups(limit:1,filter:{date_geq:$day,date_leq:$day}){sum{totalSessionDurationMs}} workersInvocationsAdaptive(limit:1,filter:{date_geq:$day,date_leq:$day}){sum{requests}}}}}";
const ACCOUNT=/^[a-f0-9]{32}$/;
const metrics={
  workers_requests:["workersInvocationsAdaptive","requests",true],
  ai_neurons:["aiInferenceAdaptiveGroups","totalNeurons",false],
  browser_ms:["browserRenderingBrowserTimeUsageAdaptiveGroups","totalSessionDurationMs",true]
};
export function usageFromGraphQL(response){
  if(!response||typeof response!=="object"||
     !(response.errors===null||response.errors===undefined||(Array.isArray(response.errors)&&response.errors.length===0)))
    throw Error("Analytics unavailable");
  const accounts=response.data?.viewer?.accounts;
  if(!Array.isArray(accounts)||accounts.length!==1)throw Error("Account analytics unavailable");
  const out={};
  for(const [key,[dataset,field,integer]] of Object.entries(metrics)){
    const rows=accounts[0][dataset];
    if(!Array.isArray(rows)||rows.length>1)throw Error("Invalid analytics dataset");
    // A successful empty aggregate is zero *observed* usage, not a
    // guarantee of zero actual usage (sampling/ingestion delay).
    const value=rows.length?rows[0]?.sum?.[field]:0;
    if(typeof value!=="number"||!Number.isFinite(value)||value<0||
       (integer&&!Number.isSafeInteger(value))||value>Number.MAX_SAFE_INTEGER)
      throw Error("Invalid analytics value");
    out[key]=value;
  }
  return out;
}
export function createSnapshot({account,plan,analytics,queriedDay,now=new Date()}){
  if(typeof account!=="string"||!ACCOUNT.test(account)||!(now instanceof Date)||!Number.isFinite(+now))
    throw Error("Invalid control-plane context");
  const day=now.toISOString().slice(0,10);
  if(day!==queriedDay)throw Error("Analytics day rollover");
  // The documented public entitlement endpoint may return an empty list.
  // Never infer Free from [] or "standard". The trusted control plane must
  // independently attest a specific resolved plan for the exact account.
  if(!plan||plan.account!==account||plan.tier!=="free"||plan.resolved!==true||
     !["verified_dashboard","verified_entitlement","agent_lee_attested"].includes(plan.source))
    throw Error("Free plan not verified");
  const verified=new Date(plan.verified_at);
  if(!Number.isFinite(+verified)||+verified>+now||+now-(+verified)>24*60*60*1000)
    throw Error("Plan evidence stale");
  return {cf_account_tag:account,plan:"free",plan_source:plan.source,
    plan_verified_at:verified.toISOString(),observed_at:now.toISOString(),utc_day:day,
    ...usageFromGraphQL(analytics)};
}
