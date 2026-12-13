import {neon} from "@neondatabase/serverless";
import {WorkflowEntrypoint} from "cloudflare:workers";
import {createHandler} from "./handler.mjs";
import {executeProbe} from "./providers.mjs";
async function reserve(env,p){
  const dsn=new URL(env.NANOU_PUBLIC_DATABASE_URL);
  if(dsn.protocol!=="postgresql:"||dsn.pathname!=="/nanou_browser_sandbox_cloud"||
     dsn.username!=="nanou_cloud_gateway"||
     !dsn.hostname.endsWith(".neon.tech")||dsn.searchParams.get("sslmode")!=="require")
    throw Error("Invalid dedicated database");
  const sql=neon(env.NANOU_PUBLIC_DATABASE_URL);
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
export default {
  async fetch(request,env,ctx) {
    return createHandler({reserve,execute:(bindings,p)=>executeProbe(bindings,p)})(
      request,{
        NANOU_FREE_PLAN_VERIFIED:env.NANOU_FREE_PLAN_VERIFIED,
        NANOU_CF_ACCOUNT_TAG:env.NANOU_CF_ACCOUNT_TAG,
        NANOU_BROWSER_PROBE_ENABLED:env.NANOU_BROWSER_PROBE_ENABLED,
        NANOU_GATEWAY_SECRET:env.NANOU_GATEWAY_SECRET,
        NANOU_PUBLIC_DATABASE_URL:env.NANOU_PUBLIC_DATABASE_URL,
        AI:env.AI,BROWSER:env.BROWSER,PROBE_WORKFLOW:ctx.exports.NanouProbeWorkflow
      });
  }
};
