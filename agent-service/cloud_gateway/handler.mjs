// Platform-neutral authenticated gateway. Fixed synthetic probes only.
const ACCOUNT=/^[a-f0-9]{64}$/;
const UUID=/^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
const OPS=new Set(["ai","browser","workflow","workflow_status"]);
const enc=new TextEncoder();
const json=(body,status=200)=>new Response(JSON.stringify(body),{status,headers:{"Content-Type":"application/json","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
const hex=bytes=>Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
const unhex=v=>Uint8Array.from(v.match(/../g),x=>parseInt(x,16));
async function boundedBody(request) {
  if(!request.body)throw Error("body");
  const reader=request.body.getReader();
  let size=0,parts=[];
  try {
    for(;;){
      const {done,value}=await reader.read();
      if(done)break;
      size+=value.byteLength;
      if(size>1024){await reader.cancel();throw Error("size");}
      parts.push(value);
    }
  } finally {reader.releaseLock();}
  const body=new Uint8Array(size);let pos=0;
  for(const part of parts){body.set(part,pos);pos+=part.byteLength;}
  return body;
}
export async function signedHeaders(secret,body){
  if(typeof secret!=="string"||!/^[a-f0-9]{64}$/.test(secret))throw Error("configuration");
  const key=await crypto.subtle.importKey("raw",unhex(secret),{name:"HMAC",hash:"SHA-256"},false,["sign"]);
  return {"Content-Type":"application/json","X-Nanou-Signature":hex(new Uint8Array(await crypto.subtle.sign("HMAC",key,enc.encode(body))))};
}
export function workflowId(account,requestId){
  if(!ACCOUNT.test(account)||!UUID.test(requestId))throw Error("identity");
  // 99 characters, below the provider's 100-character instance ID bound.
  return account+"-"+requestId.replaceAll("-","");
}
export function createHandler({reserve,execute,now=()=>Math.floor(Date.now()/1000)}){
  return async(request,env)=>{
    const url=new URL(request.url);
    if(url.pathname==="/healthz"&&request.method==="GET"&&!url.search)
      return json({service:"nanou-cloud-sandbox",mode:"synthetic",enabled:env.NANOU_FREE_PLAN_VERIFIED==="true"});
    if(url.pathname!=="/v1/probe"||request.method!=="POST"||url.search)return json({error:"Not found."},404);
    if(env.NANOU_FREE_PLAN_VERIFIED!=="true")return json({error:"Free-plan gate closed."},503);
    if(typeof env.NANOU_GATEWAY_SECRET!=="string"||!/^[a-f0-9]{64}$/.test(env.NANOU_GATEWAY_SECRET))
      return json({error:"Gateway unavailable."},503);
    if(request.headers.get("content-type")!=="application/json")return json({error:"Invalid request."},400);
    const signature=request.headers.get("x-nanou-signature")||"";
    if(!/^[a-f0-9]{64}$/.test(signature))return json({error:"Unauthorized."},401);
    let payload;
    try{
      const body=await boundedBody(request);
      const key=await crypto.subtle.importKey("raw",unhex(env.NANOU_GATEWAY_SECRET),{name:"HMAC",hash:"SHA-256"},false,["verify"]);
      if(!await crypto.subtle.verify("HMAC",key,unhex(signature),body))return json({error:"Unauthorized."},401);
      payload=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(body));
      if(!payload||typeof payload!=="object"||Array.isArray(payload)||
        Object.keys(payload).sort().join(",")!=="account,issued_at,operation,request_id,target"||
        typeof payload.account!=="string"||!ACCOUNT.test(payload.account)||
        typeof payload.request_id!=="string"||!UUID.test(payload.request_id)||
        !OPS.has(payload.operation)||!Number.isSafeInteger(payload.issued_at)||
        Math.abs(now()-payload.issued_at)>45||
        (payload.operation==="workflow_status"?
          (typeof payload.target!=="string"||!UUID.test(payload.target)):payload.target!==null))
        throw Error("schema");
    }catch{return json({error:"Invalid or expired request."},400);}
    if(payload.operation==="browser"&&env.NANOU_BROWSER_PROBE_ENABLED!=="true")
      return json({error:"Browser probe disabled."},503);
    let admission;
    try{admission=await reserve(env,payload);}catch{return json({error:"Quota store unavailable."},503);}
    if(admission!=="reserved"){
      const status=admission==="duplicate"?409:admission==="quota"?429:admission==="unavailable"?404:503;
      return json({error:status===429?"Daily or monthly quota reached.":admission==="budget_unverified"?"Budget evidence expired or unavailable.":"Operation unavailable."},status);
    }
    // Reservation committed before provider call. No automatic retry/refund.
    try{
      const result=await execute(env,payload);
      if(!result||typeof result!=="object"||Array.isArray(result)||JSON.stringify(result).length>4096)throw Error("provider");
      return json({request_id:payload.request_id,operation:payload.operation,result});
    }catch{return json({error:"Provider operation failed; attempt remains reserved."},502);}
  };
}
