// Run with node --test agent-service/tests/browser_ui.test.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

test('MCP panel selects fields without submitting and clears prior session data', async () => {
  const html = fs.readFileSync(path.join(__dirname, '../browser_ui.html'), 'utf8');
  const fields = {};
  class Option {
    constructor(text, value) { Object.assign(this, {text, value}); }
  }
  for (const [,id] of html.matchAll(/ id="([^"]+)"/g)) {
    fields[id] = {
      style: {}, value: '', items: [],
      add(o) { this.items.push(o); },
      replaceChildren(...items) { this.items = items; this.value = ''; },
      removeAttribute(name) { delete this[name]; }
    };
  }
  let receive;
  const calls = [];
  const parent = { postMessage(msg) {
    if (!msg.id) return;
    const result = {hostCapabilities:{serverTools:{}}};
    if (msg.method === 'tools/call') {
      calls.push(msg.params);
      if (msg.params.name === 'browser_session_status') {
        result.structuredContent = {status:'connected',session_id:'resumed',idle_ttl_seconds:28800};
      } else if (msg.params.name === 'browser_tabs_list') {
        result.structuredContent = {tabs:[{tab_id:'tab-a',active:true,title:'First'},{tab_id:'tab-b',active:false,title:'Second'}]};
      } else {
      result.structuredContent = {controls:[
        {label:'City', type:'select', options:['Tana','Toamasina']},
        {label:'Password', type:'password'}, {label:'Disabled', disabled:true},
        {label:'css:input'}, {label:'Code'}, {label:'Code postal'}
      ]};
      }
    }
    receive({source:parent, data:{jsonrpc:'2.0',id:msg.id,result}});
  }};
  vm.runInNewContext(html.split('<script>')[1].split('</script>')[0], {
    window:{parent, addEventListener:(_,fn)=>{receive=fn;}},
    document:{getElementById:id=>fields[id],querySelectorAll:()=>[]},
    Option, setTimeout, clearTimeout
  });
  await new Promise(resolve=>setImmediate(resolve));
  fields.sid.value='demo';
  await fields.controls.onclick();
  assert.deepEqual(fields.fields.items.map(o=>o.text), ['Sélectionner un champ','City','Code postal']);
  fields.fields.value='0';
  fields.fields.onchange();
  assert.equal(fields.target.value,'City');
  assert.equal(fields.choices.items[1].value,'Toamasina');
  assert.equal(calls.length,1);
  fields.value.value='Tana';
  await fields.select.onclick();
  assert.equal(calls[1].name,'browser_select');
  assert.equal(calls[1].arguments.option,'Tana');
  fields.shot.src='old';
  await fields.back.onclick();
  assert.equal(calls[2].name,'browser_back');
  assert.equal(fields.shot.src,undefined);
  assert.equal(fields.value.value,'');
  assert.equal(fields.choices.items.length,0);
  await fields['tabs-list'].onclick();
  assert.equal(calls[3].name,'browser_tabs_list');
  assert.equal(fields.tabs.value,'tab-a');
  fields.tabs.value='tab-b';
  fields.shot.src='previous-tab';
  fields.target.value='Old field';
  await fields['tabs-switch'].onclick();
  assert.equal(calls[4].name,'browser_tab_switch');
  assert.equal(calls[4].arguments.tab_id,'tab-b');
  assert.equal(calls[5].name,'browser_tabs_list');
  assert.equal(fields.shot.src,undefined);
  assert.equal(fields.target.value,'');
  fields.target.value='City';
  fields.sid.oninput();
  assert.equal(fields.tabs.value,'');
  assert.equal(fields.target.value,'');
  await fields.resume.onclick();
  assert.equal(fields.sid.value,'resumed');
  assert.equal(calls[6].name,'browser_session_status');
  assert.equal(calls[7].name,'browser_tabs_list');
  assert.equal(fields.tabs.value,'tab-a');
});
