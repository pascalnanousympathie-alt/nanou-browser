const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
const html=fs.readFileSync(path.join(__dirname,"../browser_ui.html"),"utf8");

async function harness({active=false, image=true, fullscreen=true, initialStatusFault=null, initialHandshakeFault=null, initialTabsFault=null}={}){
  const fields={},calls=[],requests=[],notifications=[];
  class Option{constructor(text,value){Object.assign(this,{text,value});}}
  for(const [,id] of html.matchAll(/ id="([^"]+)"/g)){
    fields[id]={style:{},value:"",items:[],add(o){this.items.push(o);},
      replaceChildren(...items){this.items=items;this.value="";},removeAttribute(k){delete this[k];}};
  }
  fields["capability-state"].hidden=true;
  let receive, current=active?"s1":"", url="https://example.org/actual", selected="tab-a", blocked=false, sends=0;
  const faults=new Map(), overrides=new Map();
  if(initialStatusFault!==null)faults.set("browser_session_status",[initialStatusFault]);
  if(initialTabsFault!==null)faults.set("browser_tabs_list",[initialTabsFault]);
  const handshakeFaults=Array.isArray(initialHandshakeFault)?[...initialHandshakeFault]:initialHandshakeFault===null?[]:[initialHandshakeFault];
  const parent={postMessage(msg){
    if(!msg.id){notifications.push(msg.method);return;}
    requests.push(msg);
    if(msg.method==="ui/initialize"&&handshakeFaults.length){
      const code=handshakeFaults.shift();
      if(code==="silent")return;
      if(code && typeof code==="object"){
        receive({source:parent,data:{jsonrpc:"2.0",id:msg.id,...code}});
        return;
      }
      receive({source:parent,data:{jsonrpc:"2.0",id:msg.id,error:{code:-32000,data:{status:code}}}});
      return;
    }
    let result={hostCapabilities:{serverTools:{}},hostContext:{availableDisplayModes:fullscreen?["inline","fullscreen"]:["inline"],displayMode:"inline"}};
    if(msg.method==="ui/request-display-mode")result={mode:msg.params.mode};
    if(msg.method==="tools/call"){
      const {name,arguments:a}=msg.params;calls.push(msg.params);
      const fault=faults.get(name)?.shift();
      if(fault!==undefined){
        receive({source:parent,data:{jsonrpc:"2.0",id:msg.id,error:typeof fault==="object"?fault:{code:-32000,data:{status:fault}}}});
        return;
      }
      if(overrides.has(name)){
        result={structuredContent:overrides.get(name)};
        receive({source:parent,data:{jsonrpc:"2.0",id:msg.id,result}});return;
      }
      let v={};
      if(name==="browser_session_status")v=current?(a.session_id?{session_id:current,closed:false,url}:{status:"connected",session_id:current,url}):{status:"no_active_session"};
      else if(name==="browser_session_create"){current="s1";url=a.url;v={session_id:current,url};}
      else if(name==="browser_tabs_list")v={session_id:current,tabs:[{tab_id:"tab-a",active:selected==="tab-a",title:"First",url},{tab_id:"tab-b",active:selected==="tab-b",title:"Second",url:"https://example.org/second"}]};
      else if(name==="browser_screenshot"){result=image?{content:[{type:"image",mimeType:"image/png",data:"aW1hZ2U="}]}:{content:[]};receive({source:parent,data:{jsonrpc:"2.0",id:msg.id,result}});return;}
      else if(name==="browser_navigate"){url=a.url;v={session_id:current,url};}
      else if(name==="browser_tab_switch"){selected=a.tab_id;v={session_id:current};}
      else if(name==="browser_form_controls")v={controls:[{label:"City",type:"select",options:["Tana","Toamasina"]},{label:"Password",type:"password"},{label:"Disabled",disabled:true},{label:"css:input"},{label:"Code"},{label:"Code postal"}]};
      else if(name==="browser_find_text")v={session_id:current,matches:3,scanned_characters:120,truncated:false};
      else if(name==="browser_resize_viewport")v={session_id:current,width:a.width,height:a.height};
      else if(name==="browser_click"){sends++;v=blocked?{blocked:true,reason:"Blocked"}:{session_id:current};}
      else if(name==="browser_session_close"){current="";v={closed:true};}
      else v={session_id:current};
      result={structuredContent:v};
    }
    receive({source:parent,data:{jsonrpc:"2.0",id:msg.id,result}});
  }};
  vm.runInNewContext(html.split("<script>")[1].split("</script>")[0],{window:{parent,addEventListener:(_,fn)=>{receive=fn;}},document:{getElementById:id=>fields[id],querySelectorAll:()=>[]},Option,URL,setTimeout:(fn,ms)=>setTimeout(fn,ms===1500?0:ms===15000?5:ms),clearTimeout});
  const settle=()=>new Promise(resolve=>setTimeout(resolve,20));
  await settle();
  return {fields,calls,requests,notifications,settle,setBlocked:v=>{blocked=v;},countClicks:()=>sends,
    fail:(name,...codes)=>faults.set(name,codes),expire:()=>{current="";},
    override:(name,value)=>overrides.set(name,value),
    notify:(method,params)=>receive({source:parent,data:{jsonrpc:"2.0",method,params}})};
}

test("initial attach renders real active tab URL and image automatically, never creates another session",async()=>{
  const h=await harness({active:true}), f=h.fields;
  assert.deepEqual(h.calls.map(x=>x.name),["browser_session_status","browser_tabs_list","browser_screenshot"]);
  assert.equal(f.sid.value,"s1");assert.equal(f.url.value,"https://example.org/actual");
  assert.equal(f.shot.src,"data:image/png;base64,aW1hZ2U=");
  assert.equal(f.placeholder.style.display,"none");
  assert.ok(!html.includes('value="https://example.com"'));
  assert.match(html,/<details id="advanced"><summary>Menu avancé/);
  await f.fullscreen.onclick();
  assert.equal(h.requests.at(-1).method,"ui/request-display-mode");
  assert.equal(h.requests.at(-1).params.mode,"fullscreen");
});

test("no active session does not invent URL or open browser; explicit navigation opens and refreshes",async()=>{
  const h=await harness(), f=h.fields;
  assert.deepEqual(h.calls.map(x=>x.name),["browser_session_status"]);
  assert.equal(f.url.value,"");assert.equal(f.sid.value,"");assert.equal(f.shot.src,undefined);
  f.url.value="https://example.org/start";await f.go.onclick();
  assert.deepEqual(h.calls.slice(-3).map(x=>x.name),["browser_session_create","browser_tabs_list","browser_screenshot"]);
  assert.equal(f.url.value,"https://example.org/start");assert.ok(f.shot.src);
  f.url.value="https://example.org/next";await f.go.onclick();
  assert.deepEqual(h.calls.slice(-3).map(x=>x.name),["browser_navigate","browser_tabs_list","browser_screenshot"]);
  assert.equal(f.url.value,"https://example.org/next");
  f.tabs.value="tab-b";await f.tabs.onchange();
  assert.equal(f.url.value,"https://example.org/second");
  assert.deepEqual(h.calls.slice(-3).map(x=>x.name),["browser_tab_switch","browser_tabs_list","browser_screenshot"]);
  await f.close.onclick();assert.equal(f.sid.value,"");assert.equal(f.shot.src,undefined);
});

test("advanced controls keep secret fields out; blocked action is never retried",async()=>{
  const h=await harness({active:true}), f=h.fields;
  await f.controls.onclick();
  assert.deepEqual(f.fields.items.map(o=>o.text),["Sélectionner un champ","City","Code postal"]);
  f.fields.value="0";f.fields.onchange();
  assert.equal(f.target.value,"City");assert.equal(f.choices.items[1].value,"Toamasina");
  f.value.value="Tana";await f.select.onclick();
  const select=h.calls.find(x=>x.name==="browser_select");assert.equal(select.arguments.option,"Tana");
  f.target.value="Demo";h.setBlocked(true);await f.click.onclick();
  assert.equal(h.countClicks(),1);assert.equal(f.notice.textContent,"Blocked");
  assert.ok(f.shot.src);
});

test("missing host image is reported and no stale screenshot is displayed",async()=>{
  const h=await harness({active:true,image:false,fullscreen:false}),f=h.fields;
  assert.equal(f.shot.src,undefined);assert.equal(f.fullscreen.hidden,true);
  assert.match(f.notice.textContent,/transmis l'image/);
  h.notify("ui/notifications/teardown",{});assert.equal(f.sid.value,"");assert.equal(f.url.value,"");
});


test("cold start retries only a read once; resumes existing ID",async()=>{
  const h=await harness({active:true,initialStatusFault:503}), f=h.fields;
  assert.deepEqual(h.calls.map(x=>x.name),["browser_session_status","browser_session_status","browser_tabs_list","browser_screenshot"]);
  assert.equal(f.sid.value,"s1");assert.ok(f.shot.src);
  assert.equal(f.status.textContent,"Hôte connecté");
});

test("temporary failure preserves known session ID; explicit confirmed expiry clears it",async()=>{
  const h=await harness({active:true}), f=h.fields;
  h.fail("browser_session_status",502,504);
  const n=h.calls.length;await f.resume.onclick();
  assert.deepEqual(h.calls.slice(n).map(x=>x.name),["browser_session_status","browser_session_status"]);
  assert.equal(f.sid.value,"s1");assert.equal(f.shot.src,undefined);
  assert.match(f.status.textContent,/vérifier/);
  h.expire();await f.resume.onclick();
  assert.equal(f.sid.value,"");assert.equal(f["session-state"].textContent,"Aucune session active");
});

test("auth denial is never retried or described as connected",async()=>{
  const h=await harness({active:true}),f=h.fields;
  h.fail("browser_session_status",401);const n=h.calls.length;
  await f.resume.onclick();
  assert.equal(h.calls.length,n+1);assert.equal(f.sid.value,"s1");
  assert.equal(f.status.textContent,"Autorisation requise");
});

test("ambiguous navigation is never replayed; reconciliation reads only",async()=>{
  const h=await harness({active:true}),f=h.fields;
  h.fail("browser_navigate",504);f.url.value="https://example.org/next";
  const n=h.calls.length;await f.go.onclick();
  assert.deepEqual(h.calls.slice(n).map(x=>x.name),["browser_navigate","browser_session_status","browser_tabs_list","browser_screenshot"]);
  assert.match(f.notice.textContent,/Action non confirmée/);
  assert.equal(f.sid.value,"s1");assert.match(f.status.textContent,/vérifier/);
  assert.ok(f.shot.src,"verified recovery frame remains visible");
  assert.match(f["session-state"].textContent,/Session active/);
});

test("malformed status is not treated as confirmed session expiry",async()=>{
  const h=await harness({active:true}),f=h.fields;
  h.override("browser_session_status",{unexpected:true});
  await f.resume.onclick();
  assert.equal(f.sid.value,"s1");assert.equal(f.shot.src,undefined);
  assert.match(f.notice.textContent,/non confirmé/);
});

test("two transient handshake failures expose an explicit reconnect without creating a session",async()=>{
  const h=await harness({active:true,initialHandshakeFault:[503,504]}),f=h.fields;
  assert.equal(h.calls.length,0);assert.equal(f.reconnect.hidden,false);
  assert.equal(f.status.textContent,"Connexion indisponible");
  await Promise.all([f.reconnect.onclick(),f.reconnect.onclick()]);
  await h.settle();
  assert.equal(h.requests.filter(x=>x.method==="ui/initialize").length,3);
  assert.deepEqual(h.calls.map(x=>x.name),["browser_session_status","browser_tabs_list","browser_screenshot"]);
  assert.equal(f.reconnect.hidden,true);assert.equal(f.sid.value,"s1");assert.ok(f.shot.src);
});

test("unconfirmed close never clears the selected session or replays close",async()=>{
  const h=await harness({active:true}),f=h.fields;
  h.override("browser_session_close",{closed:false});
  const n=h.calls.length;await f.close.onclick();
  assert.deepEqual(h.calls.slice(n).map(x=>x.name),["browser_session_close","browser_session_status","browser_tabs_list","browser_screenshot"]);
  assert.equal(f.sid.value,"s1");assert.ok(f.shot.src);
  assert.match(f.notice.textContent,/Action non confirmée/);
});

test("invalid tabs metadata does not display a stale frame or report a connected session",async()=>{
  const h=await harness({active:true}),f=h.fields;
  h.override("browser_tabs_list",{session_id:"wrong",tabs:[]});
  await f.screenshot.onclick();
  assert.equal(f.sid.value,"s1");assert.equal(f.shot.src,undefined);
  assert.match(f.notice.textContent,/Onglets non confirmés/);
  assert.match(f.status.textContent,/vérifier/);
});

test("explicit unavailable tabs use a verified basic view without replaying or inventing tabs",async()=>{
  const h=await harness({active:true,initialTabsFault:{code:-32601}}), f=h.fields;
  assert.deepEqual(h.calls.map(x=>x.name),["browser_session_status","browser_tabs_list","browser_session_status","browser_screenshot"]);
  assert.equal(f.sid.value,"s1");assert.equal(f.url.value,"https://example.org/actual");assert.ok(f.shot.src);
  assert.match(f["session-state"].textContent,/mode compatible/);
  assert.equal(f["capability-state"].hidden,false);assert.equal(f.tabs.disabled,true);
  assert.equal(f["tabs-open"].disabled,true);assert.equal(f["tabs-close"].disabled,true);
  const n=h.calls.length;await f["tabs-open"].onclick();
  assert.equal(h.calls.length,n,"disabled tab mutation cannot dispatch");
  f.url.value="https://example.org/new";await f.go.onclick();
  assert.deepEqual(h.calls.slice(n).map(x=>x.name),["browser_navigate","browser_session_status","browser_screenshot"]);
  assert.equal(f.url.value,"https://example.org/new");assert.ok(f.shot.src);
  await f["tabs-list"].onclick();
  assert.deepEqual(h.calls.slice(-2).map(x=>x.name),["browser_tabs_list","browser_screenshot"]);
  assert.equal(f.tabs.disabled,false);assert.equal(f["capability-state"].hidden,true);
});

test("basic fallback redacts status URL and rejects mismatched session",async()=>{
  const h=await harness({active:true,initialTabsFault:{code:-32601}}),f=h.fields;
  h.override("browser_session_status",{session_id:"s1",closed:false,url:"https://example.org/a?token=synthetic#private"});
  await f.screenshot.onclick();
  assert.equal(f.url.value,"https://example.org/a");
  assert.doesNotMatch(f.result.textContent,/synthetic|private/);
  h.override("browser_session_status",{session_id:"wrong",closed:false,url:"https://example.org/"});
  await f.screenshot.onclick();
  assert.equal(f.shot.src,undefined);assert.match(f.notice.textContent,/non confirmé/);
});

test("tab authorization denial and missing screenshot never select compatibility mode",async()=>{
  const h=await harness({active:true,initialTabsFault:403}),f=h.fields;
  assert.deepEqual(h.calls.map(x=>x.name),["browser_session_status","browser_tabs_list"]);
  assert.equal(f.status.textContent,"Autorisation requise");assert.equal(f["capability-state"].hidden,true);
  const h2=await harness({active:true});
  h2.fail("browser_screenshot",{code:-32601});
  await h2.fields.screenshot.onclick();
  assert.equal(h2.fields["capability-state"].hidden,true);assert.equal(h2.fields.shot.src,undefined);
});

test("capture zoom stays local and survives a refresh without extra MCP calls",async()=>{
  const h=await harness({active:true}),f=h.fields;
  const n=h.calls.length;
  f["image-zoom"].value="200";f["image-zoom"].onchange();
  assert.equal(f.shot.style.width,"200%");assert.equal(f.viewport.style.justifyContent,"flex-start");
  assert.equal(h.calls.length,n);
  await f.screenshot.onclick();assert.equal(f.shot.style.height,"200%");
  f["image-zoom"].value="invalid";f["image-zoom"].onchange();
  assert.equal(f.shot.style.width,"100%");assert.equal(f.viewport.style.justifyContent,"center");
});

test("literal search and bounded viewport presets call existing tools",async()=>{
  const h=await harness({active:true}),f=h.fields;
  f["find-query"].value="demo";await f["find-text"].onclick();
  assert.equal(h.calls.at(-1).name,"browser_find_text");
  assert.equal(h.calls.at(-1).arguments.query,"demo");
  assert.equal(f.notice.textContent,"3 occurrence(s)");
  assert.equal(JSON.parse(f.result.textContent).matches,3);
  const n=h.calls.length;
  f["viewport-size"].value="390x780";await f["viewport-apply"].onclick();
  assert.deepEqual(h.calls.slice(n).map(x=>x.name),["browser_resize_viewport","browser_tabs_list","browser_screenshot"]);
  assert.equal(h.calls[n].arguments.width,390);assert.equal(h.calls[n].arguments.height,780);
  const n2=h.calls.length;
  f["viewport-size"].value="99999x99999";await f["viewport-apply"].onclick();
  assert.equal(h.calls.length,n2);
});

test("advanced search and viewport remain unavailable in partial host mode",async()=>{
  const h=await harness({active:true,initialTabsFault:{code:-32601}}),f=h.fields;
  assert.equal(f["find-text"].disabled,true);assert.equal(f["viewport-apply"].disabled,true);
  const n=h.calls.length;
  f["find-query"].value="demo";await f["find-text"].onclick();
  f["viewport-size"].value="390x780";await f["viewport-apply"].onclick();
  assert.equal(h.calls.length,n);
});

test("explicit transient handshake error recovers automatically once",async()=>{
  const h=await harness({active:true,initialHandshakeFault:503}),f=h.fields;
  assert.equal(h.requests.filter(x=>x.method==="ui/initialize").length,2);
  assert.deepEqual(h.calls.map(x=>x.name),["browser_session_status","browser_tabs_list","browser_screenshot"]);
  assert.equal(f.sid.value,"s1");assert.equal(f.reconnect.hidden,true);
  assert.equal(f.status.textContent,"Hôte connecté");
});

test("initial authorization rejection does not attempt automatic reconnect",async()=>{
  for(const code of [401,403]){
    const h=await harness({active:true,initialHandshakeFault:code}),f=h.fields;
    assert.equal(h.requests.filter(x=>x.method==="ui/initialize").length,1);
    assert.equal(h.calls.length,0);assert.equal(f.status.textContent,"Autorisation requise");
    assert.equal(f.reconnect.hidden,false);
  }
});

test("silent initialization timeout is not automatically replayed",async()=>{
  const h=await harness({active:true,initialHandshakeFault:"silent"}),f=h.fields;
  assert.equal(h.requests.filter(x=>x.method==="ui/initialize").length,1);
  assert.equal(h.calls.length,0);assert.equal(f.reconnect.hidden,false);
  assert.equal(f.status.textContent,"Connexion indisponible");
});

test("incomplete initialization waits for explicit reconnect before notifying or reading",async()=>{
  for(const reply of [{},{result:null},{result:{}},{result:{hostCapabilities:{}}},
    {result:{hostCapabilities:{serverTools:true}}},{result:{hostCapabilities:{serverTools:[]}}}]){
    const h=await harness({active:true,initialHandshakeFault:reply});
    assert.equal(h.requests.length,1);
    assert.deepEqual(h.notifications,[]);
    assert.deepEqual(h.calls,[]);
    assert.equal(h.fields.reconnect.hidden,false);
    assert.equal(h.fields.reconnect.disabled,false);
    await h.fields.reconnect.onclick();
    await h.settle();
    assert.deepEqual(h.notifications,["ui/notifications/initialized"]);
    assert.deepEqual(h.calls.map(x=>x.name),["browser_session_status","browser_tabs_list","browser_screenshot"]);
  }
});

test("malformed reply after a gateway failure ends automatic recovery",async()=>{
  const h=await harness({initialHandshakeFault:[503,{result:null}]});
  assert.equal(h.requests.length,2);
  assert.deepEqual(h.notifications,[]);
  assert.deepEqual(h.calls,[]);
  assert.equal(h.fields.status.textContent,"Réponse de l’hôte invalide");
  assert.equal(h.fields.reconnect.disabled,false);
});

test("authorization loss clears stale state and requires explicit read-only resume",async()=>{
  const h=await harness({active:true}),f=h.fields;
  for(const code of [401,403]){
    f.target.value="City";f.value.value="Tana";
    h.fail("browser_scroll",code);
    const n=h.calls.length;
    await f["scroll-down"].onclick();
    assert.equal(f.sid.value,"s1");
    assert.equal(f.url.value,"");
    assert.equal(f.value.value,"");
    assert.equal(f.target.value,"");
    assert.equal(f.shot.src,undefined);
    assert.match(f.notice.textContent,/Reprendre/);
    h.notify("ui/notifications/tool-result",{structuredContent:{session_id:"other"}});
    await f.go.onclick();
    await f.close.onclick();
    assert.deepEqual(h.calls.slice(n).map(x=>x.name),["browser_scroll"]);
    await f.resume.onclick();
    assert.deepEqual(h.calls.slice(n+1).map(x=>x.name),["browser_session_status","browser_tabs_list","browser_screenshot"]);
    assert.equal(h.calls[n+1].arguments.session_id,"s1");
    assert.ok(f.shot.src);
  }
});

test("a failed resume keeps actions paused until a verified read",async()=>{
  const h=await harness({active:true}),f=h.fields;
  h.fail("browser_session_status",401,502,504);
  await f.resume.onclick();await f.resume.onclick();
  await f.reload.onclick();
  assert.equal(h.calls.some(x=>x.name==="browser_reload"),false);
  h.expire();await f.resume.onclick();
  assert.equal(f.sid.value,"");
  assert.equal(h.calls.some(x=>x.name==="browser_session_create"),false);
});

test("50 transient recovery cycles keep one session and perform reads only",async()=>{
  const h=await harness({active:true}),f=h.fields;
  for(let i=0;i<50;i++){
    const n=h.calls.length;
    h.fail("browser_session_status",[502,503,504][i%3]);
    await f.resume.onclick();
    assert.deepEqual(h.calls.slice(n).map(x=>x.name),["browser_session_status","browser_session_status","browser_tabs_list","browser_screenshot"]);
    assert.ok(h.calls.slice(n).every(x=>x.arguments.session_id==="s1"));
    assert.ok(f.shot.src);
  }
});
