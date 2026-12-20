"use strict";
const el=id=>document.getElementById(id);
const money=n=>new Intl.NumberFormat("fr-FR").format(n)+" Ar";
const date=s=>new Date(s).toLocaleString("fr-FR",{timeZone:"Indian/Antananarivo",dateStyle:"medium",timeStyle:"short"});
let current=null, busy=false, generation=0;
function clear(){
  current=null;
  el("content").hidden=true;
  el("rows").replaceChildren();
  el("pay").hidden=true;
  el("pay").removeAttribute("href");
  el("consent").checked=false;
  el("create").disabled=true;
}
async function api(action,body){
  const response=await fetch("/billing/papi/"+action,{method:"POST",credentials:"same-origin",cache:"no-store",
    redirect:"error",headers:{"Content-Type":"application/json"},body:JSON.stringify(body),signal:AbortSignal.timeout(16000)});
  if(!response.ok)throw new Error(String(response.status));
  return response.json();
}
function render(info){
  clear();
  current=info;
  el("plan").textContent=info.pro_until?"PRO":"Free";
  el("expiry").textContent=info.pro_until?"Manan-kery hatramin’ny "+date(info.pro_until)+" (Madagasikara).":"Tsy misy abonnement PRO mavitrika.";
  const price=money(info.amount_mga)+" · "+info.days+" andro";
  el("cost").textContent=price;
  el("terms").textContent="Ekeko ny tolotra "+price+" sy ny fandefasana ny anarako any Papi mba hamoronana rohy. Ao Papi no hanamafisako ny fandoavana.";
  el("help").textContent=info.contact;
  el("help").href="mailto:"+info.contact;
  const active=info.orders.some(o=>!o.paid&&!o.closed);
  el("decision").hidden=active;
  el("existing").hidden=!active;
  if(!info.orders.length)el("rows").textContent="Tsy mbola misy commande.";
  for(const row of info.orders){
    const item=document.createElement("article"),meta=document.createElement("div"),detail=document.createElement("small");
    item.className="row";
    meta.textContent=money(row.amount)+" · "+row.days+" andro · "+(row.paid?"Voaloa · "+row.method:row.closed?"Nifarana":"Miandry fanamarinana");
    detail.textContent=date(row.paid_at||row.created_at)+" · "+row.reference;
    meta.append(detail);item.append(meta);
    if(!row.paid&&!row.closed){
      const button=document.createElement("button");
      button.textContent="Hamarino na tohizo";
      button.onclick=()=>run("verify",{reference:row.reference});
      item.append(button);
    }
    el("rows").append(item);
  }
  el("content").hidden=false;
}
async function run(action="account",data={}){
  if(busy)return;
  busy=true;
  const epoch=++generation;
  clear();
  el("notice").textContent="Eo am-panamarinana…";
  try{
    const result=await api(action,data);
    if(epoch!==generation)return;
    const info=action==="account"?result:await api("account",{});
    if(epoch!==generation)return;
    render(info);
    el("notice").textContent="";
    if(result.status==="ready"&&info.orders.some(o=>o.reference===result.reference&&!o.paid&&!o.closed)){
      const link=new URL(result.url);
      if(link.origin!=="https://payment-form.papi.mg"||link.username||link.password)throw new Error("invalid");
      el("pay").href=link.href; el("pay").hidden=false; el("pay").focus();
      el("notice").textContent="Vonona ny rohy. Hamarino ao amin’ny Papi ny vola sy ny mpivarotra.";
    }else if(result.status==="unconfirmed")el("notice").textContent="Mbola andrasana ny valiny. Aza mandoa fanindroany.";
    else if(result.status==="paid")el("notice").textContent="Voamarina ny fandoavana.";
    else if(result.status==="closed")el("notice").textContent="Nifarana ilay rohy. Afaka manomboka vaovao ianao.";
  }catch(error){
    if(epoch!==generation)return;
    clear();
    el("notice").textContent=error.message==="401"?"Midira indray ao amin’ny kaontinao.":error.message==="409"?
      "Efa voaray ny commande. Tsindrio Havaozy raha hijery azy.":"Tsy azo hamarinina ny valiny. Tsindrio Havaozy ary jereo ny commande alohan’ny handoavana indray.";
  }finally{if(epoch===generation)busy=false;}
}
el("consent").onchange=()=>{el("create").disabled=!el("consent").checked;};
el("create").onclick=()=>{
  if(!current||!el("consent").checked||el("decision").hidden)return;
  run("checkout",{request:crypto.randomUUID(),confirm:true,amount_mga:current.amount_mga,
    days:current.days,offer_id:current.offer_id});
};
el("refresh").onclick=()=>run();
addEventListener("pagehide",()=>{generation++;busy=false;clear();});
addEventListener("pageshow",()=>run());
