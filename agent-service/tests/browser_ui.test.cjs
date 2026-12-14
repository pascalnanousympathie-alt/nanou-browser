const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
const html=fs.readFileSync(path.join(__dirname,"../browser_ui.html"),"utf8");
const png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
const url="https://academy.example/catalogue";
const tick=()=>new Promise(r=>setImmediate(r));
function harness(initial,override){
 const fields={},calls=[];
 class Option{constructor(text,value){Object.assign(this,{text,value});}}
 for(const [,id] of html.matchAll(/ id="([^"]+)"/g))fields[id]={style:{},value:"",textContent:"",items:[],add(o){this.items.push(o);},replaceChildren(...items){this.items=items;this.value="";},removeAttribute(name){delete this[name];}};
 let receive;
 const reply=(id,result)=>receive({source:parent,data:{jsonrpc:"2.0",id,result}});
 const notify=(method,params)=>receive({source:parent,data:{jsonrpc:"2.0",method,params}});
 const parent={postMessage(msg){
   if(!msg.id)return;
   if(msg.method==="ui/initialize"){if(initial)notify("ui/notifications/tool-input",{arguments:{session_id:initial}});reply(msg.id,{hostCapabilities:{serverTools:{}}});return;}
   assert.equal(msg.method,"tools/call");
   const {name,arguments:args}=msg.params;calls.push({name,args});
   const answer=override?.(name,args,msg.id,reply);
   if(answer===false)return;if(answer){reply(msg.id,answer);return;}
   let data;
   switch(name){
    case "browser_session_status":data={session_id:args.session_id,url,title:"Académie",closed:false};break;
    case "browser_screenshot":reply(msg.id,{content:[{type:"image",mimeType:"image/png",data:png}]});return;
    case "browser_session_create":data={session_id:"new",url:args.url};break;
    case "browser_form_controls":data={controls:[{label:"City",type:"select",options:["Tana","Toamasina"]},{label:"Password",type:"password"},{label:"Disabled",disabled:true},{label:"css:input"},{label:"Code"},{label:"Code postal"}]};break;
    case "browser_snapshot":data={elements:[{tag:"button",text:"Mon espace"},{tag:"button",text:"Mon espace"},{tag:"a",text:"Catalogue"},{tag:"button",text:"API token"}]};break;
    case "browser_session_close":data={session_id:args.session_id,closed:true};break;
    default:data={session_id:args.session_id,url};break;
   }
   reply(msg.id,{structuredContent:data});
 }};
 vm.runInNewContext(html.split("<script>")[1].split("</script>")[0],{window:{parent,addEventListener:(_,fn)=>{receive=fn;}},document:{getElementById:id=>fields[id],querySelectorAll:()=>[]},Option,URL,setTimeout,clearTimeout});
 return {fields,calls,notify};
}
const names=h=>h.calls.map(c=>c.name);
test("empty panel never creates default session and hides advanced fields",async()=>{
 const h=harness();await tick();assert.deepEqual(names(h),[]);assert.equal(h.fields.url.value,"");
 assert.doesNotMatch(html,/value="https:\/\/example\.com"/);assert.match(html,/<details id="advanced">/);assert.match(html,/<details id="page-actions">/);
});
test("attached session synchronizes URL and PNG once despite duplicate bootstrap",async()=>{
 const h=harness("demo");await tick();
 h.notify("ui/notifications/tool-result",{structuredContent:{session_id:"demo",url}});await tick();
 assert.deepEqual(names(h),["browser_session_status","browser_screenshot"]);assert.equal(h.fields.url.value,url);assert.equal(h.fields.sid.value,"demo");assert.equal(h.fields.shot.src,"data:image/png;base64,"+png);assert.equal(h.fields.status.textContent,"Session active");
});
test("text-content bootstrap and navigation refresh same session",async()=>{
 const h=harness();await tick();h.notify("ui/notifications/tool-result",{content:[{type:"text",text:JSON.stringify({session_id:"demo",url})}]});await tick();
 h.fields.url.value="https://another.example/";await h.fields.go.onclick();
 assert.deepEqual(names(h),["browser_session_status","browser_screenshot","browser_navigate","browser_session_status","browser_screenshot"]);assert.equal(h.calls[2].args.url,"https://another.example/");
});
test("explicit open only creates once and displays frame",async()=>{
 const h=harness();await tick();h.fields.url.value=url;await h.fields.go.onclick();await tick();
 assert.deepEqual(names(h),["browser_session_create","browser_session_status","browser_screenshot"]);assert.equal(h.fields.sid.value,"new");assert.equal(h.fields.shot.style.display,"block");
});
test("form picker filters sensitive fields; selection refreshes without extra write",async()=>{
 const h=harness("demo");await tick();await h.fields.controls.onclick();
 assert.deepEqual(h.fields.fields.items.map(o=>o.text),["Sélectionner un champ","City","Code postal"]);
 h.fields.fields.value="0";h.fields.fields.onchange();assert.equal(h.fields.target.value,"City");assert.equal(h.fields.choices.items[1].value,"Toamasina");
 h.fields.value.value="Tana";await h.fields.select.onclick();
 assert.deepEqual(names(h).slice(-3),["browser_select","browser_session_status","browser_screenshot"]);assert.equal(h.calls.find(x=>x.name==="browser_select").args.option,"Tana");assert.equal(h.fields.value.value,"");
});
test("visible action list excludes ambiguous and sensitive labels; uses existing click guard",async()=>{
 const h=harness("demo");await tick();await h.fields.snapshot.onclick();
 assert.deepEqual(h.fields.elements.items.map(x=>x.text),["Sélectionner un bouton ou un lien","Catalogue"]);
 h.fields.elements.value="Catalogue";h.fields.elements.onchange();await h.fields.click.onclick();assert.equal(h.calls.find(x=>x.name==="browser_click").args.target,"Catalogue");assert.deepEqual(names(h).slice(-3),["browser_click","browser_session_status","browser_screenshot"]);
});
test("session switch invalidates delayed old screenshot",async()=>{
 let delayed;const h=harness("old",(name,args,id,reply)=>{if(name==="browser_screenshot"&&args.session_id==="old"){delayed=()=>reply(id,{content:[{type:"image",mimeType:"image/png",data:png}]});return false;}});
 await tick();assert.ok(delayed);h.notify("ui/notifications/tool-result",{structuredContent:{session_id:"new"}});assert.equal(h.fields.shot.src,undefined);assert.equal(h.fields.sid.value,"new");delayed();await tick();await tick();
 assert.deepEqual(names(h),["browser_session_status","browser_screenshot","browser_session_status","browser_screenshot"]);assert.equal(h.calls.at(-1).args.session_id,"new");assert.equal(h.fields.shot.style.display,"block");
});
test("expired session and missing PNG never automatically recreate or replay",async()=>{
 const expired=harness("old",name=>name==="browser_session_status"?{structuredContent:{error:"Unknown or expired browser session. Create a new session."}}:undefined);await tick();assert.deepEqual(names(expired),["browser_session_status"]);assert.equal(expired.fields.status.textContent,"Session expirée");
 const missing=harness("demo",name=>name==="browser_screenshot"?{content:[{type:"text",text:"no PNG"}]}:undefined);await tick();assert.equal(missing.fields.shot.src,undefined);assert.match(missing.fields["frame-status"].textContent,/image indisponible/);assert.deepEqual(names(missing),["browser_session_status","browser_screenshot"]);
});
test("OAuth callback query stays hidden and blocked action is not replayed",async()=>{
 const h=harness("demo",(name,args)=>name==="browser_session_status"?{structuredContent:{session_id:args.session_id,url:"https://auth.example/callback?code=fixture&state=private#access_token=fixture",title:"Auth"}}:name==="browser_click"?{structuredContent:{blocked:true}}:undefined);await tick();assert.equal(h.fields.url.value,"https://auth.example/callback");h.fields.target.value="Catalogue";await h.fields.click.onclick();assert.deepEqual(names(h),["browser_session_status","browser_screenshot","browser_click"]);assert.match(h.fields.message.textContent,/bloquée/);
});
test("teardown clears frame/session and ignores later notifications",async()=>{
 const h=harness("demo");await tick();h.notify("ui/notifications/teardown",{});h.notify("ui/notifications/tool-input",{arguments:{session_id:"other"}});await tick();assert.equal(h.fields.shot.src,undefined);assert.equal(h.fields.sid.value,"");assert.equal(h.fields.url.value,"");assert.deepEqual(names(h),["browser_session_status","browser_screenshot"]);
});

test("ordinary query and fragment remain synchronized; error cannot display a stale frame",async()=>{
 const h=harness("demo",(name,args)=>name==="browser_session_status"?{structuredContent:{session_id:args.session_id,url:"https://academy.example/?q=math#catalogue",title:"Catalogue"}}:name==="browser_click"?{structuredContent:{error:"fixture network error"}}:undefined);
 await tick();assert.equal(h.fields.url.value,"https://academy.example/?q=math#catalogue");
 assert.equal(h.fields.shot.style.display,"block");
 h.fields.target.value="Catalogue";await h.fields.click.onclick();
 assert.equal(h.fields.shot.src,undefined);assert.match(h.fields.placeholder.textContent,/État à vérifier/);
 assert.deepEqual(names(h),["browser_session_status","browser_screenshot","browser_click"]);
});
