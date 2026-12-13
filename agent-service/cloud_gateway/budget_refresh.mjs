// Optional standalone, on-demand control plane. No polling, no paid fallback.
// Its credentials must be injected through an authorized host secret store.
import {QUERY,createSnapshot} from "./budget_preflight.mjs";
const API="https://api.cloudflare.com/client/v4/graphql";
export async function readAnalytics({account,token,day,fetcher=fetch}){
  if(!/^[a-f0-9]{32}$/.test(account??"")||!/^\d{4}-\d{2}-\d{2}$/.test(day??"")||
     typeof token!=="string"||token.length<16||token.length>4096||/[\s\r\n]/.test(token))
    throw Error("Analytics credentials unavailable");
  const r=await fetcher(API,{method:"POST",redirect:"error",signal:AbortSignal.timeout(10000),
    headers:{"Authorization":"Bearer "+token,"Content-Type":"application/json"},
    body:JSON.stringify({query:QUERY,variables:{id:account,day}})});
  if(!r.ok||!r.body)throw Error("Analytics unavailable");
  const reader=r.body.getReader();
  const parts=[];let total=0;
  try{
    for(;;){
      const {done,value}=await reader.read();
      if(done)break;
      total+=value.byteLength;
      if(total>65536){await reader.cancel();throw Error("Analytics response too large");}
      parts.push(value);
    }
  }finally{reader.releaseLock();}
  const bytes=new Uint8Array(total);let offset=0;
  for(const part of parts){bytes.set(part,offset);offset+=part.byteLength;}
  return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes));
}

export async function refreshBudget({account,plan,read,publish,clock=()=>new Date()}){
  // Validate plan evidence before any provider or database call. Telemetry
  // alone must not extend the lease or be used to infer the plan.
  const started=clock();
  const day=started.toISOString().slice(0,10);
  const empty={data:{viewer:{accounts:[{workersInvocationsAdaptive:[],
    aiInferenceAdaptiveGroups:[],browserRenderingBrowserTimeUsageAdaptiveGroups:[]}]}}};
  createSnapshot({account,plan,analytics:empty,queriedDay:day,now:started});
  const analytics=await read({account,day});
  const snapshot=createSnapshot({account,plan,analytics,queriedDay:day,now:clock()});
  const result=await publish(snapshot);
  if(result!=="published")throw Error("Budget publication rejected");
  return {published:true,utc_day:snapshot.utc_day,plan_source:snapshot.plan_source,
    plan_verified_at:snapshot.plan_verified_at,observed_at:snapshot.observed_at,
    workers_requests:snapshot.workers_requests,ai_neurons:snapshot.ai_neurons,browser_ms:snapshot.browser_ms};
}
