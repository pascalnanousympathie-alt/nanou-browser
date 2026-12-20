import {check,payment,refund,mutate} from './engine.js'
const base='https://api-m.sandbox.paypal.com'
export function enabled(env){
 return Boolean(env.ORIGIN?.startsWith('https://')&&env.PAYPAL_SANDBOX_ID&&env.PAYPAL_SANDBOX_SECRET&&env.PAYPAL_SANDBOX_WEBHOOK)
}
async function client(env){
 check(enabled(env),'PayPal Sandbox unavailable',503)
 async function request(path,headers,body){
  const r=await fetch(base+path,{method:body?'POST':'GET',headers,body,redirect:'error',signal:AbortSignal.timeout(9000)})
  check(r.ok,'PayPal Sandbox error',502)
  return r.json()
 }
 const auth=Buffer.from(env.PAYPAL_SANDBOX_ID+':'+env.PAYPAL_SANDBOX_SECRET).toString('base64')
 const grant=await request('/v1/oauth2/token',{Authorization:'Basic '+auth,'Content-Type':'application/x-www-form-urlencoded'},'grant_type=client_credentials')
 check(grant.access_token,'PayPal Sandbox authentication failed',502)
 return (path,body,key)=>request(path,{Authorization:'Bearer '+grant.access_token,'Content-Type':'application/json',...(key?{'PayPal-Request-Id':key}:{})},body?JSON.stringify(body):undefined)
}
export async function createPayPal(env,who,o){
 const api=await client(env)
 const order=await api('/v2/checkout/orders',{intent:'CAPTURE',purchase_units:[{reference_id:o.id,invoice_id:o.id,custom_id:who,amount:{currency_code:o.currency.toUpperCase(),value:(o.amount/100).toFixed(2)}}],payment_source:{paypal:{experience_context:{return_url:env.ORIGIN+'/payments',cancel_url:env.ORIGIN+'/billing',shipping_preference:'NO_SHIPPING'}}}},o.id)
 const link=order.links.find(x=>['approve','payer-action'].includes(x.rel))?.href
 check(link&&new URL(link).origin==='https://www.sandbox.paypal.com'&&/^[A-Z0-9]+$/.test(order.id),'Invalid approval response',502)
 return {id:order.id,url:link}
}
export function verifyOrder(o,who,provider){
 const unit=provider.purchase_units?.[0]
 check(o?.provider==='paypal'&&provider.id===o.remote&&provider.purchase_units.length===1&&unit?.custom_id===who&&unit.reference_id===o.id&&unit.invoice_id===o.id,'Order mismatch',409)
 const amount=x=>x?.currency_code===o.currency.toUpperCase()&&x.value===(o.amount/100).toFixed(2)
 check(amount(unit.amount),'Amount mismatch',409)
 const captures=unit.payments?.captures||[]
 if(!captures.length)return 'pending'
 check(captures.length===1&&amount(captures[0].amount),'Capture mismatch',409)
 const c=captures[0]
 if(c.status==='REFUNDED'&&c.id===o.intent)return 'refunded'
 if(c.status==='DECLINED'||c.status==='FAILED')return 'failed'
 return provider.status==='COMPLETED'&&c.status==='COMPLETED'&&c.id?'paid':'pending'
}
export async function reconcile(env,db,who,o,allowCapture=false,existingApi){
 check(o?.provider==='paypal'&&/^[A-Z0-9]+$/.test(o.remote||''),'Unknown order',404)
 const api=existingApi||await client(env),path='/v2/checkout/orders/'+o.remote
 let provider=await api(path)
 verifyOrder(o,who,provider)
 if(allowCapture&&o.status==='pending'&&provider.status==='APPROVED'){
  await api(path+'/capture',{},'capture-'+o.id)
  provider=await api(path)
 }
 return mutate(db,who,a=>{
  const item=a.orders.find(x=>x.id===o.id),status=verifyOrder(item,who,provider)
  if(status==='refunded'&&item.status==='paid')refund(a,item.id)
  if(status==='paid'&&item.status==='pending'){item.intent=provider.purchase_units[0].payments.captures[0].id;payment(a,item.id,true)}
  if(status==='failed')payment(a,item.id,false)
  return item.status
 })
}
export async function paypalHook(env,db,r){
 const raw=await r.text();check(raw.length<240000)
 const event=JSON.parse(raw),proof={webhook_id:env.PAYPAL_SANDBOX_WEBHOOK,webhook_event:event}
 for(const field of ['auth_algo','cert_url','transmission_id','transmission_sig','transmission_time']){
  proof[field]=r.headers.get('paypal-'+field.replaceAll('_','-'));check(proof[field],'Missing PayPal signature')
 }
 const api=await client(env)
 check((await api('/v1/notifications/verify-webhook-signature',proof)).verification_status==='SUCCESS','Invalid signature',400)
 const remote=event.resource?.supplementary_data?.related_ids?.order_id
 if(!remote||!event.event_type?.startsWith('PAYMENT.CAPTURE.'))return
 check(/^[A-Z0-9]+$/.test(remote))
 const u=(await api('/v2/checkout/orders/'+remote)).purchase_units[0]
 const row=await db.prepare('SELECT payload FROM accounts WHERE id=?').bind(u.custom_id).first()
 check(row,'Unknown account',404)
 await reconcile(env,db,u.custom_id,JSON.parse(row.payload).orders.find(o=>o.remote===remote),false,api)
}
