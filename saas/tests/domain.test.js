import test from 'node:test'
import assert from 'node:assert/strict'
import {storage} from '../store.js'
import {service} from '../service.js'
import {fresh,plans,reserve,settle,reset,payment,refund,mutate,uid} from '../engine.js'
import {webhook} from '../billing.js'
import {mkdtempSync,copyFileSync,rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import Stripe from 'stripe'
const cfg={plans,costs:{capture:2}},env={ORIGIN:'http://127.0.0.1:4173',NANOU_LOCAL_TEST:'1'}
const req=(db,path,sid='',body,origin=env.ORIGIN)=>service(new Request(env.ORIGIN+'/api/'+path,{method:body?'POST':'GET',body:body?JSON.stringify(body):undefined,headers:{origin,'content-type':'application/json',cookie:sid}}),env,db)
const login=async db=>(await req(db,'guest','',{})).headers.get('set-cookie').split(';')[0]
const insert=async(db,a)=>db.prepare('INSERT INTO accounts(id,rev,payload) VALUES(?,0,?)').bind('test',JSON.stringify(a)).run()
test('atomic quota concurrent reservations, retry and failure',async()=>{
 const db=await storage(),a=fresh();reset(a);a.used=99;await insert(db,a)
 const ids=[uid(),uid(),uid()]
 const all=await Promise.allSettled(ids.map(k=>mutate(db,'test',x=>reserve(x,cfg,'search',k))))
 assert.equal(all.filter(x=>x.status==='fulfilled').length,1)
 const key=ids[all.findIndex(x=>x.status==='fulfilled')]
 await assert.rejects(mutate(db,'test',x=>reserve(x,cfg,'search',key)),/Duplicate/)
 await mutate(db,'test',x=>{assert.equal(x.used,100);settle(x,key,false);settle(x,key,false);assert.equal(x.used,99)})
})
test('two accounts, role denial, invalid origin, revocation and session isolation',async()=>{
 const db=await storage(),s=await login(db),t=await login(db)
 const me=async cookie=>(await (await req(db,'me',cookie)).json()).account
 assert.notEqual((await me(s)).id,(await me(t)).id)
 assert.equal((await req(db,'admin',s)).status,403)
 assert.equal((await req(db,'support',s,{message:'test'},'https://other.invalid')).status,403)
 await req(db,'support',s,{message:'test'})
 assert.equal((await me(s)).tickets.length,1);assert.equal((await me(t)).tickets.length,0)
 await req(db,'logout',s,{});assert.equal(await me(s),null);assert.ok(await me(t))
})
test('expired plan, reset, reservation and session limits',()=>{
 const a=fresh();a.plan=2;a.end=1;a.used=80;reset(a);assert.equal(a.plan,0);assert.equal(a.used,0)
 const key=uid();reserve(a,cfg,'open',key);assert.throws(()=>reserve(a,cfg,'open',uid()),/Session limit/)
 settle(a,key,true,'remote');assert.throws(()=>reserve(a,cfg,'snapshot',uid(),'other'),/Unknown/)
 const b=uid();reserve(a,cfg,'capture',b,a.sessions[0].id);assert.equal(a.used,3);reset(a,Date.now()+95000);assert.ok(a.used<=1)
})
test('synthetic payment failure, duplicate confirmation and full refund',()=>{
 const a=fresh();a.orders=[{id:'1',plan:2,status:'pending'},{id:'2',plan:3,status:'pending'}]
 assert.ok(payment(a,'1',false));assert.equal(a.plan,0)
 assert.ok(payment(a,'2',true));assert.equal(a.plan,3)
 assert.equal(payment(a,'2',true),false);refund(a,'2');assert.equal(a.plan,0)
})
test('Stripe SDK test signature, replay, invalid signature, no real checkout',async()=>{
 const e={STRIPE_SECRET_KEY:'sk_test_'+uid(),STRIPE_WEBHOOK_SECRET:'whsec_'+uid()}
 const body=JSON.stringify({type:'customer.created',livemode:false,data:{object:{}}})
 const signature=Stripe.webhooks.generateTestHeaderString({payload:body,secret:e.STRIPE_WEBHOOK_SECRET})
 await webhook(e,null,body,signature);await webhook(e,null,body,signature)
 await assert.rejects(webhook(e,null,body+' ',signature),/Invalid signature/)
 const db=await storage();assert.equal((await req(db,'checkout',await login(db),{plan:1,confirm:true})).status,409)
})
test('restart and offline backup restore',async()=>{
 const dir=mkdtempSync(join(tmpdir(),'nanou-'))
 try{const file=join(dir,'qa.sqlite'),a=fresh();a.name='Fixture';await insert(await storage(null,file),a)
 copyFileSync(file,file+'.backup')
 const restored=await storage(null,file+'.backup');assert.equal(await mutate(restored,'test',x=>x.name),'Fixture')
 }finally{rmSync(dir,{recursive:true,force:true})}
})
test('OAuth start, PKCE S256, wrong state and production lock',async()=>{
 const db=await storage(),origin='https://preview.invalid',options={ORIGIN:origin,GOOGLE_CLIENT_ID:'example',GOOGLE_CLIENT_SECRET:uid()}
 const start=await service(new Request(origin+'/api/google'),options,db)
 const u=new URL(start.headers.get('location')),cookie=start.headers.get('set-cookie').split(';')[0]
 assert.equal(u.searchParams.get('code_challenge_method'),'S256')
 const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(cookie.split('=')[1]))
 assert.equal(u.searchParams.get('code_challenge'),Buffer.from(digest).toString('base64url'))
 const bad=await service(new Request(origin+'/api/callback?state=invalid&code=bad',{headers:{cookie}}),options,db)
 assert.equal(bad.status,400)
 assert.equal((await service(new Request(origin+'/api/me'),{...options,VERCEL_ENV:'production'},db)).status,403)
})
test('owner credits audited, suspended administrator blocked',async()=>{
 const db=await storage(),s=await login(db),t=await login(db)
 const me=async cookie=>(await (await req(db,'me',cookie)).json()).account
 const id=(await me(t)).id
 const owner={...env,NANOU_OWNER_ID:(await me(s)).id}
 const manage=(data)=>service(new Request(env.ORIGIN+'/api/admin',{method:'POST',body:JSON.stringify({id,reason:'QA test',...data}),headers:{origin:env.ORIGIN,'content-type':'application/json',cookie:s}}),owner,db)
 assert.equal((await manage({action:'credit',amount:10})).status,200)
 assert.equal((await me(t)).bonus,10)
 assert.equal((await manage({action:'role',role:'admin'})).status,200)
 assert.equal((await (await req(db,'admin',t)).json()).audit.length,2)
 assert.equal((await manage({action:'suspend'})).status,200)
 assert.equal((await req(db,'admin',t)).status,403)
})
test('PayPal sandbox order binding, settlement and refund checks',async()=>{
 const {verifyOrder,enabled}=await import('../paypal.js')
 assert.equal(enabled(env),false)
 const o={provider:'paypal',id:uid(),amount:500,currency:'usd',remote:'EXAMPLE'}
 const amount={currency_code:'USD',value:'5.00'}
 const unit={amount,reference_id:o.id,invoice_id:o.id,custom_id:'qa'}
 const order={id:o.remote,purchase_units:[unit],status:'APPROVED'}
 assert.equal(verifyOrder(o,'qa',order),'pending')
 assert.throws(()=>verifyOrder(o,'someone',order))
 assert.throws(()=>verifyOrder({...o,amount:100},'qa',order))
 unit.payments={captures:[{id:'capture',status:'COMPLETED',amount}]}
 order.status='COMPLETED'
 assert.equal(verifyOrder(o,'qa',order),'paid')
 unit.payments.captures[0].status='REFUNDED'
 assert.equal(verifyOrder({...o,intent:'capture'},'qa',order),'refunded')
})
test('SQLite rejects replay beyond display history and keeps balance',async()=>{
 const db=await storage(),key=uid();await insert(db,reset(fresh()))
 await mutate(db,'test',a=>reserve(a,cfg,'search',key))
 await mutate(db,'test',a=>{settle(a,key,true);a.events=[]})
 await assert.rejects(mutate(db,'test',a=>reserve(a,cfg,'search',key)),/Duplicate/)
 await mutate(db,'test',a=>assert.equal(a.used,1))
 await db.close()
})
test('OAuth cancellation consumes state and rejects replay',async()=>{
 const db=await storage(),origin='https://preview.invalid',options={ORIGIN:origin,GOOGLE_CLIENT_ID:'test',GOOGLE_CLIENT_SECRET:uid()}
 const start=await service(new Request(origin+'/api/google'),options,db)
 const state=new URL(start.headers.get('location')).searchParams.get('state'),cookie=start.headers.get('set-cookie').split(';')[0]
 const cancel=()=>service(new Request(origin+'/api/callback?error=access_denied&state='+state,{headers:{cookie}}),options,db)
 assert.equal((await cancel()).status,303)
 assert.equal((await cancel()).status,400)
 await db.close()
})
test('expired login and two sessions, logout prevents reuse',async()=>{
 const db=await storage(),first=await login(db),second=await login(db)
 const uid=(await (await req(db,'me',first)).json()).account.id
 await db.prepare('UPDATE access SET expiry=? WHERE uid=?').bind(1,uid).run()
 assert.equal((await req(db,'devices',first)).status,401)
 assert.equal((await req(db,'devices',second)).status,200)
 await req(db,'logout',second,{})
 assert.equal((await req(db,'devices',second)).status,401)
 await db.close()
})
test('per-user movement history and duplicate subscription renewal',async()=>{
 const db=await storage(),first=await login(db),second=await login(db)
 const id=(await (await req(db,'me',first)).json()).account.id
 await mutate(db,id,a=>{const key=uid();reserve(a,cfg,'search',key);settle(a,key,true,null,20)})
 assert.equal((await (await req(db,'ledger',first)).json()).length,1)
 assert.deepEqual(await (await req(db,'ledger',second)).json(),[])
 const a=fresh();a.plan=2;a.end=1000;a.orders=[{id:'renew',status:'pending',plan:2}]
 payment(a,'renew',true,900);payment(a,'renew',true,901)
 assert.equal(a.end,1000+30*86400000)
 await db.close()
})
test('server pricing, owner-only discount, withdrawal and tamper rejection',async()=>{
 const db=await storage(),s=await login(db),t=await login(db)
 const owner={...env,NANOU_OWNER_ID:(await (await req(db,'me',s)).json()).account.id}
 const offer={plan:2,annual:false,promo:'TEST25'}
 const change=(cookie,percent)=>service(new Request(env.ORIGIN+'/api/admin',{method:'POST',body:JSON.stringify({action:'promo',code:offer.promo,percent,reason:'Sandbox'}),headers:{origin:env.ORIGIN,'content-type':'application/json',cookie}}),owner,db)
 assert.equal((await change(t,25)).status,403)
 assert.equal((await change(s,25)).status,200)
 assert.equal((await (await req(db,'quote',t,{...offer,amount:1})).json()).amount,1125)
 assert.equal((await change(s,0)).status,200)
 assert.equal((await req(db,'quote',t,offer)).status,422)
 await db.close()
})
