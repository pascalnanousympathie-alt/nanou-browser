import {neon} from "@neondatabase/serverless";
import {dedicatedDsn} from "./runtime_config.mjs";
import {readAnalytics,refreshBudget} from "./budget_refresh.mjs";
try {
  const account=process.env.NANOU_CF_ACCOUNT_TAG;
  const plan=JSON.parse(process.env.NANOU_PLAN_ATTESTATION??"null");
  const dsn=dedicatedDsn(process.env.NANOU_BUDGET_PUBLISHER_DSN,"nanou_cloud_budget_publisher");
  const sql=neon(dsn);
  const result=await refreshBudget({account,plan,
    read:({account,day})=>readAnalytics({account,day,token:process.env.NANOU_BUDGET_ANALYTICS_TOKEN}),
    publish:async s=>{
      const rows=await sql.query("SELECT nanou_browser_sandbox.publish_cloud_budget_snapshot($1::text,$2::text,$3::timestamptz,$4::timestamptz,$5::bigint,$6::numeric,$7::bigint) AS result",
        [s.cf_account_tag,s.plan_source,s.plan_verified_at,s.observed_at,s.workers_requests,s.ai_neurons,s.browser_ms]);
      return rows[0]?.result;
    }});
  console.log(JSON.stringify(result));
} catch {
  // Never print raw provider errors, tokens, DSNs, request headers or env.
  console.error("Budget refresh closed: verify fresh plan evidence, Analytics and publisher credentials.");
  process.exitCode=1;
}
