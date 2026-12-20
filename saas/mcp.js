import {tools,check,uid} from './engine.js';
export async function rpc(env,op,b,session){
 const url=new URL(env.NANOU_MCP_URL);
 check(url.protocol==='https:'&&url.pathname==='/mcp'&&!url.search&&!url.username&&!url.password,'Invalid upstream',503);
 let channel='',version='2025-06-18';
 const headers=()=>({'Content-Type':'application/json',Accept:'application/json, text/event-stream',Authorization:'Bearer '+env.NANOU_AGENT_API_KEY,...(channel?{'Mcp-Session-Id':channel,'MCP-Protocol-Version':version}:{})});
 async function send(method,params,notice=false){
  const id=uid(),r=await fetch(url,{method:'POST',headers:headers(),redirect:'error',signal:AbortSignal.timeout(40000),body:JSON.stringify({jsonrpc:'2.0',method,params,...(notice?{}:{id})})});
  check(r.ok,'MCP unavailable',502);channel=r.headers.get('Mcp-Session-Id')||channel;
  if(notice){await r.body?.cancel();return}
  const reader=r.body.getReader(),decoder=new TextDecoder();let raw='';
  try{for(;;){const part=await reader.read();if(part.done)break;raw+=decoder.decode(part.value,{stream:true});check(raw.length<5000000,'Response too large',502);
   if(r.headers.get('content-type')?.includes('text/event-stream')){
    for(const line of raw.split(/\r?\n/).slice(0,-1))if(line.startsWith('data:')){const j=JSON.parse(line.slice(5));if(j.id===id&&j.result)return j.result}
   }
  }}finally{await reader.cancel()}
  const j=JSON.parse(raw);check(j.id===id&&j.result,'MCP error',502);return j.result
 }
 try{
  version=(await send('initialize',{protocolVersion:version,capabilities:{},clientInfo:{name:'nanou-preview',version:'1.0'}})).protocolVersion;
  await send('notifications/initialized',{},true);
  const args=session?{session_id:session}:{};
  if(['open','tab','navigate'].includes(op)){let u=new URL(b.url);check(u.protocol==='https:'&&!u.username&&!u.password&&u.href.length<=2048);args.url=u.href}
  if(op==='search')args.query=String(b.text||'').slice(0,200);
  if(['switch','drop'].includes(op))args.tab_id=String(b.tab||'').slice(0,64);
  if(op==='fill'){check(b.confirm===true);args.target=String(b.target||'').slice(0,150);args.value=String(b.text||'').slice(0,500)}
  const result=await send('tools/call',{name:'browser_'+tools[op],arguments:args});
  check(!result.isError,'Action refused',422);
  if(op==='capture'){const image=result.content?.find(c=>c.type==='image');check(image?.mimeType==='image/png','No capture',502);return {image:image.data}}
  const data=result.structuredContent||JSON.parse(result.content[0].text);check(!data.error,'Action refused',422);return data
 }finally{if(channel)await fetch(url,{method:'DELETE',headers:headers(),redirect:'error',signal:AbortSignal.timeout(2500)}).catch(()=>{})}
}
