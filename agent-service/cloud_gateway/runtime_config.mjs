const DATABASE="/nanou_browser_sandbox_cloud";
export function dedicatedDsn(value,role){
  if(typeof value!=="string"||!["nanou_cloud_gateway_runtime","nanou_cloud_budget_publisher"].includes(role))
    throw Error("Invalid dedicated database");
  let d;
  try{d=new URL(value);}catch{throw Error("Invalid dedicated database");}
  if(d.protocol!=="postgresql:"||d.pathname!==DATABASE||d.username!==role||!d.password||
     !/^[a-z0-9.-]+\.neon\.tech$/.test(d.hostname)||d.port!==""||d.hash||
     d.searchParams.getAll("sslmode").length!==1||d.searchParams.get("sslmode")!=="require"||
     [...d.searchParams.keys()].some(k=>!["sslmode","channel_binding"].includes(k))||
     (d.searchParams.has("channel_binding")&&d.searchParams.get("channel_binding")!=="require"))
    throw Error("Invalid dedicated database");
  return value;
}
export function gatewayBindings(env,ctx){
  return {
    NANOU_FREE_PLAN_VERIFIED:env.NANOU_FREE_PLAN_VERIFIED,
    NANOU_CF_ACCOUNT_TAG:env.NANOU_CF_ACCOUNT_TAG,
    NANOU_BROWSER_PROBE_ENABLED:env.NANOU_BROWSER_PROBE_ENABLED,
    NANOU_GATEWAY_SECRET:env.NANOU_GATEWAY_SECRET,
    NANOU_PUBLIC_DATABASE_URL:env.NANOU_PUBLIC_DATABASE_URL,
    AI:env.AI,BROWSER:env.BROWSER,
    PROBE_WORKFLOW:env.NanouProbeWorkflow??ctx?.exports?.NanouProbeWorkflow
  };
}
