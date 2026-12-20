import {check,mutate,payment,refund} from './engine.js';
export async function gateway(env){
 check(env.STRIPE_SECRET_KEY?.startsWith('sk_test_')&&env.STRIPE_WEBHOOK_SECRET?.startsWith('whsec_'),'Sandbox unavailable',503);
 const Stripe=(await import('stripe')).default;return new Stripe(env.STRIPE_SECRET_KEY,{timeout:9000,maxNetworkRetries:1})
}
export async function checkout(env,who,o){
 const stripe=await gateway(env);
 return stripe.checkout.sessions.create({mode:'payment',payment_method_types:['card'],client_reference_id:o.id,metadata:{who,order:o.id},
  payment_intent_data:{metadata:{who,order:o.id}},
  line_items:[{quantity:1,price_data:{currency:o.currency,unit_amount:o.amount,product_data:{name:'NANOU • '+o.name+(o.annual?' · 365 days':' · 30 days')}}}],
  success_url:env.ORIGIN+'/payments',cancel_url:env.ORIGIN+'/billing'},{idempotencyKey:o.id})
}
export async function webhook(env,db,raw,signature){
 const stripe=await gateway(env);let event;
 try{event=stripe.webhooks.constructEvent(raw,signature,env.STRIPE_WEBHOOK_SECRET)}catch{check(false,'Invalid signature')}
 check(!event.livemode);const obj=event.data.object;
 if(event.type==='charge.refunded'){
  const pi=await stripe.paymentIntents.retrieve(obj.payment_intent),charge=await stripe.charges.retrieve(obj.id);
  if(!charge.refunded||charge.amount_refunded!==pi.amount_received)return;
  await mutate(db,pi.metadata.who,a=>{const o=a.orders.find(x=>x.id===pi.metadata.order);check(o&&o.intent===pi.id);if(o.status==='paid')refund(a,o.id)});return
 }
 if(!['checkout.session.completed','checkout.session.expired','checkout.session.async_payment_failed'].includes(event.type))return;
 const s=await stripe.checkout.sessions.retrieve(obj.id,{expand:['payment_intent.latest_charge']});
 check(!s.livemode);
 const {who,order}=s.metadata;
 await mutate(db,who,a=>{
  const o=a.orders.find(x=>x.id===order);
  check(o&&o.remote===s.id&&s.amount_total===o.amount&&s.currency===o.currency&&s.client_reference_id===order);
  if(s.payment_status==='paid'&&s.payment_intent?.status==='succeeded'&&!s.payment_intent.latest_charge?.refunded){o.intent=s.payment_intent.id;payment(a,order,true)}
  else if(s.status==='expired'||event.type.endsWith('_failed'))payment(a,order,false)
 })
}
