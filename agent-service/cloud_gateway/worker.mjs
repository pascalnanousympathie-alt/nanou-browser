import {neon} from "@neondatabase/serverless";
import {WorkflowEntrypoint} from "cloudflare:workers";
import {createHandler} from "./handler.mjs";
import {executeProbe} from "./providers.mjs";
import {dedicatedDsn,gatewayBindings} from "./runtime_config.mjs";
import {runGatewaySmoke,isFixedSmokePayload,runGatewayBrowserSmoke,isFixedBrowserSmokePayload} from "./runtime_smoke.mjs";
async function reserve(env,p){
  const sql=neon(dedicatedDsn(env.NANOU_PUBLIC_DATABASE_URL,"nanou_cloud_gateway_runtime"));
  const rows=await sql.query("SELECT nanou_browser_sandbox.reserve_cloud_budgeted_attempt($1::text,$2::text,$3::uuid,$4::text,$5::uuid) AS result",[env.NANOU_CF_ACCOUNT_TAG,p.account,p.request_id,p.operation,p.target]);
  return rows[0]?.result;
}
export class NanouProbeWorkflow extends WorkflowEntrypoint{
  async run(event,step){
    if(event.payload?.version!==1)throw Error("Invalid probe");
    const a=await step.do("validate",async()=>({valid:true}));
    return await step.do("complete",async()=>({passed:a.valid}));
  }
}
function handlerFor(bindings){
  return request=>createHandler({reserve,execute:(env,p)=>executeProbe(env,p)})(request,bindings);
}
export class NanouRuntimeSmokeWorkflow extends WorkflowEntrypoint{
  async run(event,step){
    if(this.env.NANOU_SMOKE_ENABLED!=="true")
      throw Error("Smoke flag closed");
    const browser=isFixedBrowserSmokePayload(event.payload);
    if(!browser&&!isFixedSmokePayload(event.payload))
      throw Error("Invalid fixed smoke payload");
    const bindings=gatewayBindings(this.env);
    const run=browser?runGatewayBrowserSmoke:runGatewaySmoke;
    return await step.do(browser?"fixed-browser-smoke":"fixed-gateway-smoke",{
      retries:{limit:0,delay:"1 second",backoff:"constant"},timeout:"1 minute"
    },()=>run({handler:handlerFor(bindings),bindings,instanceId:event.instanceId}));
  }
}
export default {
  async fetch(request,env,ctx) {
    return handlerFor(gatewayBindings(env,ctx))(request);
  }
};
