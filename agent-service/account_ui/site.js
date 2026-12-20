"use strict";
const el = id => document.getElementById(id);
const say = (id,s) => {el(id).textContent=s;};
const date = t => new Date(1000*t).toLocaleString("fr-MG",{timeZone:"Indian/Antananarivo"});
let view, wallet, generation=0;
async function api(action,data={}) {
  const r=await fetch("/api/"+action,{method:"POST",redirect:"error",cache:"no-store",
    credentials:"same-origin",headers:{"Content-Type":"application/json","X-Nanou-Web":"sandbox"},
    body:JSON.stringify(data)});
  if(r.status===401) {
    el("account").hidden=true;
    disconnect();
    throw new Error("login");
  }
  if(!r.ok) throw new Error("refused");
  return r.json();
}
function report(e) {
  say("notice",e.message==="login" ? "Tapitra ny fidirana. Midira indray ao amin’ny tranonkala." :
    "Tsy vita ny fangatahana. Havaozy ny tantara alohan’ny hanandramana indray.");
}
function button(parent,label,fn) {
  const b=document.createElement("button");b.textContent=label;
  b.onclick=async()=>{b.disabled=true;try{await fn();}catch(e){report(e);}finally{b.disabled=false;}};
  parent.append(b);
}
function list(id,items,format) {
  const node=el(id);node.replaceChildren();
  if(!items.length) node.textContent="Tsy misy aloha.";
  for(const item of items) {
    const row=document.createElement("article");format(row,item);node.append(row);
  }
}
async function send(kind,target="") {
  await api(kind,{target});await refresh();say("notice","Voaray ny fangatahana. Miandry fanamarinana.");
}
const names={paid_test:"Voamarina",pending_test:"Miandry fanamarinana",
  refund_requested:"Miandry famerenam-bola",refunded_test:"Voarakitra ny famerenana andrana"};
async function refresh() {
  view=await api("state");
  const u=view.usage;
  say("plan",u.plan.toUpperCase()+" · "+u.month);
  say("usage",u.used+" asa vita · "+(u.remaining===null?"Tsy misy fetra isam-bolana":u.remaining+" sisa"));
  el("meter").hidden=u.limit===null;
  if(u.limit){el("meter").max=u.limit;el("meter").value=u.used;}
  say("valid",u.plan==="pro"?"Manan-kery hatramin’ny "+date(u.pro_until):"Miova isaky ny fiandohan’ny volana UTC ny quota.");
  say("offer",view.checkout_enabled?"PRO andrana · "+view.sandbox_mga+" MGA · 30 andro":"Mikatona ny checkout amin’ity instance ity.");
  const pending=sessionStorage.getItem("pending-checkout");
  if(pending&&view.history.some(r=>r.reference===pending&&r.settled_at))sessionStorage.removeItem("pending-checkout");
  el("bred").disabled=el("bred").hidden=!view.hosted_card;
  if(!view.hosted_card&&el("provider").value==="BRED")el("provider").value="MVOLA";
  el("checkout").disabled=!view.checkout_enabled;
  el("quote").disabled=!wallet||!view.testnet_enabled;
  say("chain",view.testnet_enabled?"Faktiora testnet mandritra ny 15 minitra.":"Tsy mbola misy mpandray testnet voamarina.");
  list("history",view.history,(row,r)=>{
    row.textContent=date(r.created_at)+" · "+r.provider+" · "+r.amount_mga+" MGA · "+names[r.status]+" ";
    if(!r.settled_at)return;
    button(row,"Reçu andrana",async()=>{
      const data=await api("receipt",{reference:r.reference});
      const a=document.createElement("a");
      a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
      a.download="nanou-recu-test.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
    });
    if(r.status==="paid_test")button(row,"Hangataka famerenana",()=>send("refund",r.reference));
  });
  list("profiles",view.profiles,(row,p)=>{
    row.textContent=p.origin+" · "+date(p.expires_at)+" ";
    button(row,"Fafao ny profil",async()=>{
      if(confirm("Hofafana tanteraka eto ny profil voatahiry ho an’ny "+p.origin+"?")){
        await api("revoke",{id:p.profile_id,confirm:true});await refresh();
      }
    });
  });
  list("invoices",view.testnet,(row,r)=>{
    row.textContent=r.asset+" · "+r.status+" · "+date(r.expires_at);
    if(!r.settled_at&&view.testnet_enabled){
      const input=document.createElement("input");input.placeholder="Hash testnet 0x…";
      input.maxLength=66;input.setAttribute("aria-label","Hash testnet");row.append(input);
      button(row,"Hamarino",async()=>{
        await api("verify",{invoice:r.invoice,txid:input.value});await refresh();
      });
    }
  });
  say("requests",view.requests.filter(r=>!r.resolved_at).length+" fangatahana mbola misokatra.");
  el("account").hidden=false;
  say("notice",sessionStorage.getItem("pending-checkout")?"Jereo ny tantara rehefa miverina avy any Papi.":"");
}
el("reload").onclick=()=>refresh().catch(report);
el("support").onclick=()=>send("support").catch(report);
el("erase").onclick=()=>{if(confirm("Alefa ny fangatahana famafana angona?"))send("erase").catch(report);};
el("checkout").onclick=async()=>{
  if(!view?.checkout_enabled||!confirm("Hanokatra ny pejy Papi Sandbox ho an’ny andrana?"))return;
  el("checkout").disabled=true;
  const previous=sessionStorage.getItem("pending-checkout");
  if(previous&&!confirm("Efa nisy fangatahana. Efa nohamarininao ve ny tantara ary te hamorona commande hafa ianao?")){
    el("checkout").disabled=false;return;
  }
  const request=crypto.randomUUID();
  sessionStorage.setItem("pending-checkout",request);
  try{
    const {hosted,reference}=await api("checkout",{request,provider:el("provider").value});
    const url=new URL(hosted);
    if(url.origin!=="https://payment-form.papi.mg"||url.username||url.password)throw new Error();
    sessionStorage.setItem("pending-checkout",reference);
    location.assign(url.href);
  }catch(e){report(e);}
};
function disconnect(){
  ++generation;
  if(wallet)for(const event of ["accountsChanged","chainChanged","disconnect"])
    wallet.removeListener(event,disconnect);
  wallet=null;el("quote").disabled=true;el("disconnect").hidden=true;
  el("connect").disabled=false;say("wallet","Tsy mifandray");
}
el("disconnect").onclick=disconnect;
el("connect").onclick=async()=>{
  const provider=window.ethereum;
  if(!provider?.request||!provider.on||!provider.removeListener){
    say("wallet","Tsy misy wallet EIP-1193 eto.");return;
  }
  const attempt=++generation;el("connect").disabled=true;
  try{
    if(await provider.request({method:"eth_chainId"})!=="0xaa36a7")throw new Error("network");
    const [addr]=await provider.request({method:"eth_requestAccounts"});
    if(!/^0x[0-9a-f]{40}$/i.test(addr)||await provider.request({method:"eth_chainId"})!=="0xaa36a7")
      throw new Error("network");
    if(generation!==attempt)return;
    wallet=provider;
    for(const event of ["accountsChanged","chainChanged","disconnect"])provider.on(event,disconnect);
    say("wallet","Sepolia · "+addr.slice(0,6)+"…"+addr.slice(-4));
    el("disconnect").hidden=false;el("quote").disabled=!view.testnet_enabled;
  }catch(e){
    disconnect();
    say("wallet",e.message==="network"?"Fidio ny tambajotra Sepolia aloha.":"Tsy vita ny fifandraisana.");
  }
};
el("quote").onclick=async()=>{
  if(!wallet||!view.testnet_enabled)return;
  el("quote").disabled=true;
  try{
    const q=await api("quote",{asset:el("asset").value});await refresh();
    say("chain","Sepolia · "+q.asset+" · "+q.units+" unités de base · "+q.recipient+" · "+date(q.expires_at));
  }catch(e){report(e);}
};
window.addEventListener("pagehide",()=>{
  disconnect();view=null;el("account").hidden=true;
  for(const id of ["history","invoices","profiles","requests","chain"])el(id).replaceChildren();
});
window.addEventListener("pageshow",()=>refresh().catch(report));
