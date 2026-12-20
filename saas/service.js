import {enabled,createPayPal,reconcile,paypalHook} from './paypal.js'
import {createHash,randomBytes} from 'node:crypto';
import {quote,fresh,plans,tools,uid,now,check,reset,reserve,settle,mutate} from './engine.js';
import {rpc} from './mcp.js';
import {checkout,webhook} from './billing.js';
const hash=x=>createHash('sha256').update(x).digest('base64url'),token=()=>randomBytes(32).toString('base64url'),json=(x,status=200,headers={})=>Response.json(x,{status,headers:{'cache-control':'no-store',...headers}});
export async function service(r,env,db){
 const u=new URL(r.url),p=u.pathname.replace(/^\/api\//,''),origin=env.ORIGIN,post=r.method==='POST';
 const secure=origin?.startsWith('https://'), cookie=(k,v,age)=>k+'='+v+'; Path=/; HttpOnly; SameSite=Lax; Max-Age='+age+(secure?'; Secure':'');
 const read=k=>r.headers.get('cookie')?.split('; ').find(x=>x.startsWith(k+'='))?.slice(k.length+1)||'';
 const redirect=(to,c)=>new Response(null,{status:303,headers:{Location:to,'Set-Cookie':c,'Cache-Control':'no-store'}});
 const google=!!(secure&&env.GOOGLE_CLIENT_ID&&env.GOOGLE_CLIENT_SECRET), mcp=!!(env.NANOU_MCP_URL&&env.NANOU_AGENT_API_KEY),stripe=!!(secure&&env.STRIPE_SECRET_KEY?.startsWith('sk_test_')&&env.STRIPE_WEBHOOK_SECRET?.startsWith('whsec_'));
 const q=(sql,...a)=>db.prepare(sql).bind(...a);
 const insert=async(id,data)=>q('INSERT INTO accounts(id,rev,payload) VALUES(?,0,?) ON CONFLICT(id) DO NOTHING',id,JSON.stringify(data)).run();
 const get=async id=>JSON.parse((await q('SELECT payload FROM accounts WHERE id=?',id).first())?.payload||'null');
 const issue=async(id,kind,ttl,secret=token())=>{await q('INSERT INTO access(digest,uid,expiry,kind) VALUES(?,?,?,?)',hash(secret),id,now()+ttl*1000,kind).run();return secret};
 const config=async()=>await get('_config')||{plans,costs:{capture:2},audit:[]};
 try{
  check(!env.VERCEL_ENV||env.VERCEL_ENV==='preview','Preview only',403);
  const paypal=enabled(env);
  if(p==='health'){
   if(db)await q('SELECT uid FROM movements WHERE 1=0').all()
   return json({service:'nanou',paypal,google,mcp,stripe,db:!!db,preview:true})
  }
  if(!db){if(p==='admin')return json({error:'Sign in required'},401);if(p==='me')return json({account:null,plans,google:false,mcp:false,stripe:false});check(false,'Database offline',503)}
  check(origin&&u.origin===origin,'Origin mismatch',403);
  if(post&&p==='paypal-hook'){await paypalHook(env,db,r);return json({ok:true})}
  if(post&&p==='webhook'){const raw=await r.text();check(raw.length<250000);await webhook(env,db,raw,r.headers.get('stripe-signature'));return json({ok:true})}
  if(post)check(r.headers.get('origin')===origin&&r.headers.get('content-type')?.startsWith('application/json'),'Invalid origin',403);
  const b=post?await r.json():{};check(JSON.stringify(b).length<8192);
  const cb=origin+'/api/callback';
  if(p==='google'&&!post){
   check(google,'Google unavailable',503);const verifier=token(),state=token();
   await q('DELETE FROM access WHERE expiry<=?',now()).run();
   await issue(hash(verifier),'auth',600,state);
   return redirect('https://accounts.google.com/o/oauth2/v2/auth?'+new URLSearchParams({client_id:env.GOOGLE_CLIENT_ID,redirect_uri:cb,response_type:'code',scope:'openid email profile',state,code_challenge:hash(verifier),code_challenge_method:'S256',prompt:'select_account'}),cookie('proof',verifier,600))
  }
  if(p==='callback'&&!post){
   const verifier=read('proof'),state=u.searchParams.get('state'),code=u.searchParams.get('code');
   check(google&&verifier&&state);
   check((await q("DELETE FROM access WHERE digest=? AND uid=? AND kind='auth' AND expiry>?",hash(state),hash(verifier),now()).run()).meta.changes===1,'Invalid OAuth state');
   if(u.searchParams.get('error')==='access_denied')return redirect('/login',cookie('proof','',0));
   check(code);const grant=await fetch('https://oauth2.googleapis.com/token',{method:'POST',body:new URLSearchParams({client_id:env.GOOGLE_CLIENT_ID,client_secret:env.GOOGLE_CLIENT_SECRET,redirect_uri:cb,grant_type:'authorization_code',code,code_verifier:verifier})}).then(x=>x.json());
   check(grant.access_token,'Google authorization failed',401);
   const profile=await fetch('https://openidconnect.googleapis.com/v1/userinfo',{headers:{authorization:'Bearer '+grant.access_token}}).then(x=>x.json());
   check(profile.sub&&profile.email_verified===true,'Verification required',401);
   const id=hash('google:'+profile.sub);await insert(id,fresh(String(profile.name||'Nanou').slice(0,80)));
   return redirect('/dashboard',cookie('sid',await issue(id,'login',86400),86400))
  }
  if(p==='guest'&&post){
   check(env.NANOU_LOCAL_TEST==='1'&&!env.VERCEL&&!env.NETLIFY&&origin.startsWith('http://127.0.0.1:'),'Local tests only',403);
   const id=uid();await insert(id,fresh('Test '+id.slice(0,5)));return json({ok:true},200,{'set-cookie':cookie('sid',await issue(id,'login',3600),3600)})
  }
  const digest=hash(read('sid')),auth=await q("SELECT uid FROM access WHERE digest=? AND kind='login' AND expiry>?",digest,now()).first();
  const id=auth?.uid,a=id?await get(id):null,cfg=await config();
  const role=id===env.NANOU_OWNER_ID&&id?'owner':a?.role,admin=['owner','admin'].includes(role);
  if(p==='ledger'&&!post){
   check(a&&!a.suspended,'Access denied',403)
   const rows=await q('SELECT payload FROM movements WHERE uid=? ORDER BY at_ms DESC LIMIT 10000',id).all()
   return json(rows.map(({payload})=>{const {session,...e}=JSON.parse(payload);return e}))
  }
  if(p==='me'&&!post){
   if(a){reset(a);a.role=role;a.id=id;a.sessions=a.sessions.map(({remote,...s})=>s);delete a.audit;a.events=a.events.map(({session,...e})=>e);a.orders=a.orders.map(({intent,remote,...o})=>o)}
   return json({account:a,plans:cfg.plans,google,mcp,stripe,paypal,local:env.NANOU_LOCAL_TEST==='1'&&!env.VERCEL&&!env.NETLIFY})
  }
  check(a,'Please sign in',401);
  if(p==='devices'&&!post){const rows=await q("SELECT digest,expiry FROM access WHERE kind='login' AND uid=? AND expiry>?",id,now()).all();return json(rows.map(x=>({key:x.digest.slice(0,12),expiry:+x.expiry,current:x.digest===digest})))}
  if(p==='admin'&&!post){
   check(!a.suspended,"Suspended",403);
   check(admin||role==='support','Forbidden',403);
   const rows=await q("SELECT id,payload FROM accounts WHERE id<>? LIMIT 500",'_config').all();
   return json({promos:role==='owner'?cfg.promos||[]:[],audit:admin?[...cfg.audit,...rows.flatMap(row=>JSON.parse(row.payload).audit||[])].sort((a,b)=>b.at-a.at).slice(0,300):[],users:rows.map(x=>{let t=reset(JSON.parse(x.payload));return {id:x.id,name:t.name,role:x.id===env.NANOU_OWNER_ID?'owner':t.role,suspended:t.suspended,tickets:t.tickets,...admin&&{used:t.used,plan:t.plan,sessions:t.sessions.length,orders:t.orders.map(o=>({status:o.status,amount:o.amount,currency:o.currency,at:o.at,settled:o.settled,refundedAt:o.refundedAt,provider:o.provider}))}}})})
  }
  check(post,'Method not allowed',405);
  if(p==='logout'){await q("DELETE FROM access WHERE digest=?",digest).run();return json({},200,{'set-cookie':cookie('sid','',0)})}
  if(p==='revoke'){await q("DELETE FROM access WHERE uid=? AND kind='login' AND digest<>?",id,digest).run();return json({ok:true})}
  if(p==='delete'){
   check(b.confirm==='DELETE'&&role!=='owner'&&!a.sessions.length&&!a.orders.length,'Close sessions or contact support',409);
   await q('DELETE FROM access WHERE uid=?',id).run();await q('DELETE FROM accounts WHERE id=?',id).run();return json({ok:true})
  }
  check(!a.suspended,'Suspended',403);
  if(p==='support'){check(typeof b.message==='string'&&b.message.trim().length>=4&&b.message.length<=800);await mutate(db,id,x=>{check(x.tickets.length<15,'Ticket limit',429);x.tickets.push({id:uid(),message:b.message,at:now()})});return json({ok:true})}
  if(p==='admin'){
   check(admin||role==='support'&&b.action==='resolve','Forbidden',403);
   check(typeof b.reason==='string'&&b.reason.trim().length>=3&&b.reason.length<=160);
   const audit={at:now(),actor:id,action:b.action,reason:b.reason,target:b.id};
   if(['plan','cost','promo'].includes(b.action)){
    check(role==='owner','Owner only',403);await insert('_config',cfg);
    await mutate(db,'_config',x=>{
     if(b.action==='promo'){
      check(typeof b.code==='string'&&/^[A-Z0-9-]{3,24}$/.test(b.code)&&Number.isInteger(b.percent)&&b.percent>=0&&b.percent<=80)
      x.promos=(x.promos||[]).filter(p=>p.until>now()&&p.code!==b.code)
      check(x.promos.length<100)
      if(b.percent)x.promos.push({code:b.code,percent:b.percent,until:now()+30*86400000})
      audit.target=b.code;audit.percent=b.percent
     }else if(b.action==='cost'){check(Object.hasOwn(tools,b.op)&&Number.isInteger(b.cost)&&b.cost>0&&b.cost<=1000);x.costs[b.op]=b.cost}
     else {check(Number.isInteger(b.plan)&&b.plan>=0&&b.plan<4&&[b.price,b.quota,b.slots].every(Number.isSafeInteger)&&b.price>=0&&b.price<=5000&&(!b.plan?b.price===0:b.price>0)&&b.quota>0&&b.quota<=1e6&&b.slots>0&&b.slots<=8);Object.assign(x.plans[b.plan],{price:b.price,quota:b.quota,slots:b.slots})}
     x.audit=[audit,...x.audit].slice(0,300)
    })
   }else{
    check(b.id&&b.id!=='_config'&&b.id!==env.NANOU_OWNER_ID&&b.id!==id);
    await mutate(db,b.id,x=>{
     check(role==='owner'||x.role==='user'||b.action==='resolve','Forbidden',403);
     if(b.action==='resolve'){const t=x.tickets.find(v=>v.id===b.ticket);check(t);t.resolved=true}
     else if(b.action==='suspend')x.suspended=!x.suspended;
     else if(b.action==='credit'){check(Number.isInteger(b.amount)&&b.amount>0&&b.amount<=10000);reset(x);x.bonus+=b.amount}
     else if(b.action==='role'){check(role==='owner'&&['support','admin','user'].includes(b.role),'Forbidden',403);x.role=b.role}
     else check(false);
     x.audit=[audit,...x.audit].slice(0,300)
    })
   }
   return json({ok:true})
  }
  if(p==='paypal-sync'){
   const o=a.orders.find(x=>x.id===b.order)
   check(o&&b.confirm===true)
   return json({status:await reconcile(env,db,id,o,true)})
  }
  if(p==='quote')return json({amount:quote(cfg,b.plan,b.annual,b.promo)})
  if(p==='checkout'){
   const provider=b.provider||'stripe'
   check((provider==='paypal'?paypal:provider==='stripe'&&stripe)&&b.confirm===true&&Number.isInteger(b.plan)&&b.plan>0&&b.plan<=3,'Sandbox unavailable',409);
   const plan=cfg.plans[b.plan],o={provider,id:uid(),at:now(),name:plan.name,plan:b.plan,annual:!!b.annual,currency:'usd',amount:quote(cfg,b.plan,b.annual,b.promo),status:'pending'};
   check(o.amount===b.amount,'Price changed',409);
   await mutate(db,id,x=>{check(!x.orders.some(t=>t.status==='pending')&&x.orders.length<100,'Order pending or limit reached',409);x.orders.unshift(o)});
   let s;try{s=await (provider==="paypal"?createPayPal:checkout)(env,id,o)}catch{await mutate(db,id,x=>{x.orders.find(v=>v.id===o.id).status='failed'});check(false,'Sandbox error',502)}
   check(!s.livemode&&new URL(s.url).origin===(provider==='paypal'?'https://www.sandbox.paypal.com':'https://checkout.stripe.com'));
   await mutate(db,id,x=>{x.orders.find(v=>v.id===o.id).remote=s.id});return json({url:s.url})
  }
  if(p==='pause'){await mutate(db,id,x=>{let s=reset(x).sessions.find(v=>v.id===b.session);check(s);s.paused=true});return json({ok:true})}
  if(p==='run'){
   check(mcp,'MCP offline',503);
   const remote=await mutate(db,id,x=>{check(!x.suspended,'Suspended',403);reserve(x,cfg,b.op,b.id,b.session);return x.sessions.find(s=>s.id===b.session)?.remote});
   let out;try{out=await rpc(env,b.op,b,remote)}catch(e){await mutate(db,id,x=>settle(x,b.id,false));throw e}
   await mutate(db,id,x=>settle(x,b.id,true,out.session_id,Buffer.byteLength(JSON.stringify(out))));
   delete out.session_id;return json(out)
  }
  check(false,'Unknown route',404)
 }catch(e){const code=Number.isInteger(e.code)&&e.code>=400&&e.code<=599?e.code:500;return json({error:code===500?'Service unavailable':e.message},code)}
}
