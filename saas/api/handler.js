import {service} from '../service.js'
import {storage} from '../store.js'
let ready
export async function handle(req,env){
 if(env.NETLIFY&&env.CONTEXT==='production')return new Response('Preview only',{status:403})
 const db=env.DATABASE_URL||(!env.NETLIFY&&!env.VERCEL&&env.NANOU_SQLITE)?await(ready??=storage(env.DATABASE_URL,env.NANOU_SQLITE)):null
 return service(req,env,db)
}
export default async function(req,res){
 try{
 const body=[];let length=0
 for await(const chunk of req){length+=chunk.length;if(length>260000){res.statusCode=413;res.end();return}body.push(chunk)}
 const host=req.headers.host
 const origin=process.env.ORIGIN||'https://'+host
 if(new URL(origin).host!==host||!req.url.startsWith('/')||req.url.startsWith('//'))throw Error()
 const q=new Request(origin+req.url,{method:req.method,headers:req.headers,body:body.length?Buffer.concat(body):undefined})
 const response=await handle(q,{...process.env,ORIGIN:origin})
 res.writeHead(response.status,Object.fromEntries(response.headers))
 res.end(Buffer.from(await response.arrayBuffer()))
 }catch{res.writeHead(503);res.end('Unavailable')}
}
