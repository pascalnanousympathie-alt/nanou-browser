import {workflowId} from "./handler.mjs";
export const MODEL="@cf/meta/llama-3.1-8b-instruct-fast";
export const SYNTHETIC_HTML="<!doctype html><html><head><title>Nanou synthetic cloud</title></head><body><h1>Nanou browser probe</h1></body></html>";
const STATES=new Set(["queued","running","paused","errored","terminated","complete","waiting","waitingForPause","unknown"]);
export async function executeProbe(env,p){
  if(p.operation==="ai"){
    const r=await env.AI.run(MODEL,{messages:[{role:"user",content:"Reply with exactly the word OK."}],max_tokens:8,temperature:0});
    const text=r?.response??r?.choices?.[0]?.message?.content;
    if(typeof text!=="string"||!/^OK\.?$/i.test(text.trim()))throw Error("AI response");
    return {passed:true,model:MODEL};
  }
  if(p.operation==="workflow"){
    const id=workflowId(p.account,p.request_id);
    const instance=await env.PROBE_WORKFLOW.create({id,params:{version:1}});
    if(instance.id!==id)throw Error("workflow ID");
    return {accepted:true};
  }
  if(p.operation==="workflow_status"){
    const instance=await env.PROBE_WORKFLOW.get(workflowId(p.account,p.target));
    const r=await instance.status();
    if(!STATES.has(r.status))throw Error("workflow state");
    return {status:r.status};
  }
  if(p.operation==="browser"){
    // Provider-owned one-shot session, no persistent browser or caller URL.
    const r=await env.BROWSER.quickAction("screenshot",{
      html:SYNTHETIC_HTML,setJavaScriptEnabled:false,rejectRequestPattern:[".*"],
      viewport:{width:640,height:360},actionTimeout:5000,
      gotoOptions:{waitUntil:"domcontentloaded",timeout:5000},
      screenshotOptions:{type:"png",fullPage:false}
    });
    if(!r.ok || r.headers.get("content-type")?.split(";")[0]!=="image/png" || !r.body)
      throw Error("browser output");
    const reader=r.body.getReader();
    const signature=[];let size=0;
    try{
      for(;;){
        const {done,value}=await reader.read();
        if(done)break;
        size+=value.byteLength;
        if(size>512*1024){await reader.cancel();throw Error("browser output");}
        for(const byte of value.subarray(0,Math.max(0,8-signature.length)))signature.push(byte);
      }
    }finally{reader.releaseLock();}
    if(signature.join(",")!=="137,80,78,71,13,10,26,10")throw Error("browser output");
    return {passed:true,fixture:"nanou-cloud-sandbox",png_bytes:size};
  }
  throw Error("Unsupported operation");
}
