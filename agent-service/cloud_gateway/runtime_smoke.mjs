// One private, operator-triggered synthetic smoke, never a public MCP tool.
import {signedHeaders,workflowId} from "./handler.mjs";
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
// The provider's REST instances API stores params as a JSON string;
// the binding API may deliver an object. Accept only this exact fixture.
export function isFixedSmokePayload(payload){
  if(typeof payload==="string"){
    if(payload!=='{"version":1}')return false;
    payload=JSON.parse(payload);
  }
  return payload!==null&&typeof payload==="object"&&!Array.isArray(payload)&&
    Object.keys(payload).length===1&&Object.hasOwn(payload,"version")&&payload.version===1;
}

async function digest(s){
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s))),b=>b.toString(16).padStart(2,"0")).join("");
}
async function requestId(instance,operation){
  const h=await digest(instance+":"+operation);
  return h.slice(0,8)+"-"+h.slice(8,12)+"-4"+h.slice(13,16)+"-8"+h.slice(17,20)+"-"+h.slice(20,32);
}
async function invoke(handler,body,headers){
  const r=await handler(new Request("https://nanou-smoke.invalid/v1/probe",{method:"POST",body,headers}));
  const data=await r.json();
  return {status:r.status,data};
}
export async function runGatewaySmoke({handler,bindings,instanceId,now=()=>Math.floor(Date.now()/1000)}){
  if(!UUID.test(instanceId??"")||typeof handler!=="function"||bindings.NANOU_FREE_PLAN_VERIFIED!=="true")
    throw Error("Smoke unavailable");
  const account=await digest("nanou-runtime-smoke-v1");
  const aiId=await requestId(instanceId,"ai");
  const aiBody=JSON.stringify({account,issued_at:now(),operation:"ai",request_id:aiId,target:null});
  const aiHeaders=await signedHeaders(bindings.NANOU_GATEWAY_SECRET,aiBody);
  const bad=await invoke(handler,aiBody,{...aiHeaders,"X-Nanou-Signature":"00".repeat(32)});
  if(bad.status!==401)return {auth_status:bad.status,passed:false};
  const ai=await invoke(handler,aiBody,aiHeaders);
  if(ai.status!==200||ai.data?.result?.passed!==true)
    return {auth_status:bad.status,ai_status:ai.status,passed:false};
  const replayBody=JSON.stringify({account,issued_at:now(),operation:"ai",request_id:aiId,target:null});
  const duplicate=await invoke(handler,replayBody,await signedHeaders(bindings.NANOU_GATEWAY_SECRET,replayBody));
  if(duplicate.status!==409)return {auth_status:bad.status,ai_status:ai.status,duplicate_status:duplicate.status,passed:false};
  const wfId=await requestId(instanceId,"workflow");
  const wfBody=JSON.stringify({account,issued_at:now(),operation:"workflow",request_id:wfId,target:null});
  const wf=await invoke(handler,wfBody,await signedHeaders(bindings.NANOU_GATEWAY_SECRET,wfBody));
  return {auth_status:401,ai_status:200,duplicate_status:409,workflow_status:wf.status,
    ...(wf.status===200&&wf.data?.result?.accepted===true?{workflow_instance:workflowId(account,wfId),passed:true}:{passed:false})};
}

export function isFixedBrowserSmokePayload(payload){
  if(typeof payload==="string"){
    if(payload!=='{"version":1,"operation":"browser"}')return false;
    payload=JSON.parse(payload);
  }
  return payload!==null&&typeof payload==="object"&&!Array.isArray(payload)&&
    Object.keys(payload).length===2&&Object.hasOwn(payload,"version")&&payload.version===1&&
    Object.hasOwn(payload,"operation")&&payload.operation==="browser";
}
export async function runGatewayBrowserSmoke({handler,bindings,instanceId,now=()=>Math.floor(Date.now()/1000)}){
  if(!UUID.test(instanceId??"")||typeof handler!=="function"||
      bindings.NANOU_FREE_PLAN_VERIFIED!=="true"||bindings.NANOU_BROWSER_PROBE_ENABLED!=="true")
    throw Error("Browser smoke unavailable");
  const account=await digest("nanou-runtime-browser-smoke-v1");
  const id=await requestId(instanceId,"browser");
  const body=JSON.stringify({account,issued_at:now(),operation:"browser",request_id:id,target:null});
  const r=await invoke(handler,body,await signedHeaders(bindings.NANOU_GATEWAY_SECRET,body));
  const output=r.data?.result;
  const passed=r.status===200&&output?.passed===true&&output.fixture==="nanou-cloud-sandbox"&&
    Number.isSafeInteger(output.png_bytes)&&output.png_bytes>=8&&output.png_bytes<=512*1024;
  return {passed,browser_status:r.status,...(passed?{png_bytes:output.png_bytes}:{})};
}
