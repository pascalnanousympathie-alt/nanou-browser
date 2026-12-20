export const plans=[
 {name:'Free',price:0,quota:100,slots:1},{name:'Starter',price:5,quota:1000,slots:1},
 {name:'Pro',price:15,quota:5000,slots:3},{name:'Business',price:39,quota:15000,slots:5}];
export const tools={open:'session_create',navigate:'navigate',snapshot:'snapshot',capture:'screenshot',tabs:'tabs_list',tab:'tab_create',switch:'tab_switch',drop:'tab_close',controls:'form_controls',fill:'fill',search:'search',back:'back',reload:'reload',resume:'session_status',close:'session_close'};
export const uid=()=>crypto.randomUUID(),now=()=>Date.now();
export function check(ok,msg='Invalid request',code=400){if(!ok)throw Object.assign(new Error(msg),{code})}
export function fresh(name='Guest',role='user'){return {name,role,plan:0,end:0,bonus:0,period:'',used:0,sessions:[],events:[],orders:[],audit:[],tickets:[],suspended:false}}
export function reset(a,t=now()){
 const month=new Date(t).toISOString().slice(0,7);
 if(a.period!==month){a.period=month;a.used=0;a.bonus=0}
 if(a.end<=t){a.plan=0;a.end=0}
 a.sessions=a.sessions.filter(s=>s.at>t-1800000);
 for(const e of a.events)if(e.state==='pending'&&e.at<t-90000){e.state='expired';if(e.month===month)a.used=Math.max(0,a.used-e.cost)}
 return a
}
export function reserve(a,config,op,id,session){
 reset(a);check(Object.hasOwn(tools,op)&&/^[a-z0-9-]{20,64}$/i.test(id));
 check(!a.events.some(e=>e.id===id),'Duplicate operation',409);
 check(a.events.filter(e=>e.at>now()-60000).length<30,'Rate limited',429);
 const plan=config.plans[a.plan], cost=op==='close'?0:config.costs[op]??1;
 if(op==='open')check(a.sessions.length+a.events.filter(e=>e.op==='open'&&e.state==='pending').length<plan.slots,'Session limit',429);
 if(!['search','open'].includes(op)){
  const s=a.sessions.find(s=>s.id===session);check(s,'Unknown session',404);
  check(!s.paused||['resume','close'].includes(op),'Paused',409);
  check(!a.events.some(e=>e.session===session&&e.state==='pending'),'Session busy',409)
 }
 check(!cost||a.used+cost<=plan.quota+a.bonus,'Quota exhausted',429);
 a.used+=cost;a.events.unshift({id,at:now(),month:a.period,cost,op,session,state:'pending'});
 if(a.events.length>1000)a.events=a.events.filter((e,i)=>i<1000||e.state==='pending')
}
export function settle(a,id,ok,remote,bytes=0){
 const e=a.events.find(v=>v.id===id);if(e?.state!=='pending')return;
 e.state=ok?'ok':'failed';e.ms=now()-e.at;e.bytes=bytes;
 if(!ok){if(a.period===e.month)a.used=Math.max(0,a.used-e.cost);return}
 if(e.op==='open'){check(remote);a.sessions.push({id:uid(),remote,at:now(),start:now(),paused:false})}
 const s=a.sessions.find(x=>x.id===e.session);
 if(s){s.at=now();s.paused=false;if(e.op==='close'){e.duration=now()-s.start;a.sessions=a.sessions.filter(x=>x!==s)}}
}
export function payment(a,order,paid,t=now()){
 const o=a.orders.find(x=>x.id===order);check(o,'Order missing',404);
 if(o.status!=='pending')return false;
 o.status=paid?'paid':'failed';o.settled=t;
 if(paid){const from=a.plan===o.plan?Math.max(a.end,t):t;a.plan=o.plan;a.end=from+(o.annual?365:30)*86400000;a.active=o.id}
 return true
}
export function refund(a,id){
 const o=a.orders.find(x=>x.id===id);check(o?.status==='paid','Not refundable',409);
 o.status='refunded';o.refundedAt=now();if(a.active===id){a.plan=0;a.end=0;a.active=null}
}
export async function mutate(db,id,fn){
 for(let i=0;i<12;i++){
  const row=await db.prepare('SELECT rev,payload FROM accounts WHERE id=?').bind(id).first();check(row,'Account unavailable',401);
  const a=JSON.parse(row.payload),value=fn(a);
  if(await db.commit(id,JSON.parse(row.payload),a,row.rev))return value
 }
 check(false,'Write conflict',409)
}
export function quote(cfg,plan,annual,code=''){
 check(Number.isInteger(plan)&&plan>=1&&plan<=3&&typeof annual==='boolean')
 check(typeof code==='string'&&code.length<=24)
 const amount=cfg.plans[plan].price*(annual?1200:100)
 if(!code)return amount
 const promo=cfg.promos?.find(x=>x.code===code.toUpperCase()&&x.until>now())
 check(promo,'Invalid or expired coupon',422)
 return Math.round(amount*(100-promo.percent)/100)
}
