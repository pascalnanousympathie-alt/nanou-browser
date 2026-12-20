import {projectedDays} from "./forecast.js"
const $=s=>document.querySelector(s),root=$('#view'),escapeHTML=v=>String(v??'').replace(/[&<>"']/g,x=>'&#'+x.charCodeAt(0)+';'),E=escapeHTML
const offline=location.protocol==='file:'||window.NANOU_OFFLINE
const pref=(key,val)=>{try{if(val!=null)localStorage.setItem('nanou.'+key,val);return localStorage.getItem('nanou.'+key)}catch{return null}}
let lang=pref('lang')||'fr',page=offline?location.hash.slice(1)||'/':location.pathname,year=false,mode='actions',range=30,dates=[],state={},demo=false,draw=0,toastTimer,output='',shot='',selected='',busy=false,admin=null,devices=[]
const t=s=>s.split('|')[['fr','en','mg'].indexOf(lang)]||s.split('|')[0],fmt=n=>Number(n).toLocaleString(lang==='fr'?'fr-FR':'en-US'),date=x=>x?new Date(x).toISOString().slice(0,10):'—'
const names={features:'Fonctions|Features|Asa',pricing:'Tarifs|Pricing|Sarany',login:'Connexion|Sign in|Hiditra',dashboard:'Vue d’ensemble|Overview|Topimaso',browser:'Navigateur|Browser|Navigateur',sessions:'Sessions',usage:'Consommation|Usage|Fampiasana',billing:'Abonnement|Plan|Tolotra',payments:'Paiements|Payments|Fandoavana',invoices:'Factures|Invoices|Faktiora',integrations:'Intégrations|Integrations|Fampifandraisana','api-keys':'Clés API|API keys|Lakile API',history:'Historique|History|Tantara',settings:'Paramètres|Settings|Fikirana',documentation:'Documentation|Docs|Torolalana',support:'Assistance|Support|Fanampiana',status:'État du service|Service status|Satan’ny tolotra',admin:'Administration|Admin|Fitantanana',privacy:'Confidentialité|Privacy|Tsiambaratelo',terms:'Conditions|Terms|Fepetra',refund:'Remboursements|Refunds|Famerenam-bola',security:'Sécurité|Security|Fiarovana'}
const paths=['dashboard','browser','sessions','usage','history','billing','payments','invoices','integrations','api-keys','settings','admin']
const icons={dashboard:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',browser:'M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0M3 12h18M12 3q-8 9 0 18 8-9 0-18',sessions:'M4 5h16v12H4zM9 21h6M12 17v4M4 9h16',usage:'M4 20V9M10 20V4M16 20v-7M22 20V7',history:'M3 11a9 9 0 1 1 3 8M3 4v7h6M12 7v6l4 2',billing:'M2 5h20v14H2zM2 10h20M6 15h4',integrations:'M9 8l-4 4 4 4M15 8l4 4-4 4M3 4h18v16H3z',security:'M12 2l8 4v6q-1 7-8 10-7-3-8-10V6zM8 12l3 3 5-6',arrow:'M4 12h16m-6-6 6 6-6 6',spark:'M12 2l2 8 8 2-8 2-2 8-2-8-8-2 8-2z',settings:'M4 6h16M4 18h16M8 3v6M16 15v6M4 12h16M12 9v6'}
const icon=k=>'<svg aria-hidden="true" class="i" viewBox="0 0 24 24"><path d="'+(icons[k]||icons.billing)+'"/></svg>'
const A=(key,label,css='')=>'<a class="'+css+(page==='/'+key?' active':'')+'" href="'+(offline?'#':'')+'/'+key+'" data-nav="'+key+'">'+(label||t(names[key]))+'</a>'
const B=(key,label,css='',attr='')=>'<button type="button" class="'+css+'" data-act="'+key+'" '+attr+'>'+label+'</button>'
const opts=(arr,current)=>arr.map(([v,l])=>'<option value="'+E(v)+'" '+(String(current)===String(v)?'selected':'')+'>'+E(l)+'</option>').join('')
const title=k=>'<h1>'+t(names[k])+'</h1>',panel=s=>'<div class="box">'+s+'</div>',notice=s=>'<div class="note">'+s+'</div>'
const brand=()=>A('','<img src="/icons/mark.svg" alt="">NANOU','brand')
const offers=[['Free',0,100,1],['Starter',5,1000,1],['Pro',15,5000,3],['Business',39,15000,5]].map(([name,price,quota,slots])=>({name,price,quota,slots}))
function toast(msg){$('#toast').textContent=msg;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').textContent='',4200)}
async function request(path,data){
 if(offline)throw Error('Offline')
 const r=await fetch('/api/'+path,data?{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(data)}:{cache:'no-store'})
 const j=await r.json();if(!r.ok)throw Error(j.error||'HTTP '+r.status);return j
}
const trial={name:'Nora · Demo',plan:1,role:'user',used:0,end:Date.now()+14*864e5,bonus:0,sessions:[],orders:[{name:'Starter',amount:500,currency:'usd',status:'paid',id:'DEMO-001',at:Date.now()-16*864e5}],events:[]}
for(let i=0;i<84;i++){const at=Date.now()-i*864e5;for(let j=0;j<3+Math.round(4+4*Math.cos(i*.9)+i%5);j++)trial.events.push({at:at-j*60000,op:['snapshot','open','search','navigate','capture'][j%5],cost:j%5===4?2:1,state:(j+i)%31?'ok':'failed',ms:550+j*97,duration:j===0?125000:0,bytes:2321})}
trial.used=trial.events.filter(x=>date(x.at).slice(0,7)===date(Date.now()).slice(0,7)&&x.state==='ok').reduce((v,x)=>v+x.cost,0)
function nav(){return '<header>'+brand()+'<nav id="top">'+['features','pricing','documentation','support'].map(k=>A(k)).join('')+'</nav><div class="flex"><select id="lang" aria-label="Language">'+opts([['fr','FR'],['en','EN'],['mg','MG']],lang)+'</select>'+A(state.account||demo?'dashboard':'login',state.account||demo?t('Espace|Workspace|Kaonty'):t(names.login)+' ↗','btn')+B('menu','☰','mobile','aria-label="Menu" aria-expanded="false"')+'</div></header>'}
const foot=()=>'<footer class="row">'+brand()+'<div class="flex">'+['documentation','status','security','privacy','terms','refund','support'].map(k=>A(k)).join('')+'</div><small>© NANOU · Preview</small></footer>'
function globe(){
 const c=$('canvas');if(!c)return;const ctx=c.getContext('2d'),w=940,r=307,pi=Math.PI;c.width=c.height=w;
 const pts=[];for(let i=-30;i<=30;i++){let a=i*pi/63,n=Math.round(132*Math.cos(a));for(let j=0;j<n;j++)pts.push([Math.cos(a),Math.sin(a),j*2*pi/n,i,j])}
 const rot=matchMedia('(prefers-reduced-motion: reduce)').matches;let last=-100
 function paint(ms){if(!c.isConnected)return;if(!rot)draw=requestAnimationFrame(paint);if(ms-last<50||document.hidden)return;last=ms;ctx.clearRect(0,0,w,w);ctx.save();ctx.translate(466,467);ctx.rotate(-.34);
 const g=ctx.createRadialGradient(90,-65,20,0,0,r);g.addColorStop(0,'#030303');g.addColorStop(.7,'#0e0804');g.addColorStop(1,'#351102');ctx.fillStyle=g;ctx.beginPath();ctx.arc(0,0,r,0,pi*2);ctx.fill();
 for(const [co,si,b,i,j] of pts){const lon=b+ms*.000075,z=co*Math.cos(lon);if(z<0)continue;let x=co*Math.sin(lon),y=si,land=Math.sin(lon*5+si*7)+Math.cos(lon*8-si*6)+Math.cos(si*13+lon*3)*.8+Math.sin(23*lon+si*22)*.33;let sz=(1.3+1.6*z)*(land>0?1:.65);ctx.fillStyle=land>0?(z>.25?'#ff7717':'#ff6500'):'#76401e';ctx.fillRect(x*r-sz,y*r-sz,2*sz,2*sz)}
 for(let n of [1,2,3]){ctx.beginPath();ctx.strokeStyle=n===1?'#ff7316':n===2?'#a24a1c':'#5e351d';ctx.lineWidth=n===1?2:1;ctx.ellipse(0,0,345+40*n,90+24*n,-.09*n,-.5,pi+.55);ctx.stroke()}
 for(let [x,y] of [[-246,-113],[70,195],[142,-117]]){ctx.fillStyle='#fff';ctx.shadowBlur=20;ctx.shadowColor='#ff8c00';ctx.beginPath();ctx.arc(x,y,6,0,pi*2);ctx.fill();ctx.lineWidth=1;ctx.beginPath();ctx.arc(x,y,14,0,pi*2);ctx.strokeStyle='#ff8c00';ctx.stroke()}
 ctx.translate(369,-68);ctx.rotate(-.02);ctx.fillStyle='#ff6500';ctx.beginPath();ctx.moveTo(0,-46);ctx.lineTo(40,24);ctx.lineTo(0,9);ctx.lineTo(-34,26);ctx.closePath();ctx.fill();ctx.restore()}
 paint(0)
}
const triples=[
 ['browser','Naviguer|Browse|Mitety','Ouvrez une page publique dans une session isolée. Retrouvez son titre, son texte et ses liens.|Open a public page in an isolated session. Read its title, text and links.|Manokafa pejy ao anaty session mitokana. Vakio ny lohateny sy rohy.'],
 ['integrations','Piloter avec MCP|Control with MCP|Baiko MCP','Demandez une recherche ou une capture depuis un client MCP autorisé.|Ask for a search or screenshot from an authorized MCP client.|Manaova fikarohana na fakana sary amin’ny MCP nahazo alalana.'],
 ['usage','Maîtriser les coûts|Track cost|Araho ny sarany','Suivez vos actions et consultez les crédits restants avant de relancer une tâche.|Check remaining credits before starting your next task.|Jereo ny crédit sisa alohan’ny hanombohana asa.']]
const features=()=>'<section class="band"><span class="kicker">Nanou Browser Agent AI</span><h2>'+t('De la recherche au résultat.|From search to result.|Avy amin’ny fikarohana ho amin’ny vokatra.')+'</h2><div class="grid">'+triples.map(([k,n,d])=>panel(icon(k)+'<h3>'+t(n)+'</h3><p>'+t(d)+'</p>')).join('')+'</div>'+A('documentation',t(names.documentation)+' ↗','btn')+'</section>'
function playground(){return '<section class="band" id="demo"><div class="bar"><h2>'+t('Essayez une commande.|Try a command.|Andramo ny baiko.')+'</h2><span class="pill">'+t('Démo locale · sans crédit|Local demo · no credits|Andrana eto ihany')+'</span></div><div class="console"><div class="bar"><span class="dots">● ● ●</span><span class="micro">NANOU / MCP</span></div><div class="pad"><div class="flex"><select id="sample" aria-label="Action">'+opts([['snapshot','browser_snapshot'],['tabs','browser_tabs_list'],['status','browser_session_status']],'snapshot')+'</select>'+B('sample',t('Exécuter|Run|Alefa')+' →','primary')+'</div><output id="terminal" aria-live="polite">› example.org\n'+t('Choisissez une commande pour lire sa réponse simulée.|Choose a command for a simulated response.|Misafidiana baiko hijerena valiny santionany.')+'</output></div></div></section>'}
function pricing(internal=false){
 return '<section class="'+(internal?'':'band')+'"><div class="bar"><h2>'+t('Choisissez votre rythme.|Pick your pace.|Fidio ny tolotra.')+'</h2>'+B('annual',year?t('Annuel|Annual|Isan-taona')+' ⇄':t('Mensuel|Monthly|Isam-bolana')+' ⇄')+'</div><p>'+t('Tarifs provisoires en USD. Paiement unique en test, sans reconduction automatique.|Provisional USD pricing. One-time test checkout with no auto-renewal.|Sarany andrana USD. Tsy misy fanavaozana mandeha ho azy.')+'</p>'+(internal&&!demo&&(state.stripe||state.paypal)?'<label>'+t('Paiement de test|Test checkout|Fandoavana andrana')+'<select id="provider">'+(state.stripe?'<option value="stripe">Stripe</option>':'')+(state.paypal?'<option value="paypal">PayPal</option>':'')+'</select></label><label>'+t('Code promo facultatif|Optional coupon|Kaody fihenam-bidy')+'<input id="promo" maxlength="24"></label>':'')+'<div class="plans">'+(state.plans||offers).map((p,i)=>'<article class="box '+(i===2?'pro':'')+'"><h3>'+E(p.name)+'</h3><b>$'+p.price*(year?12:1)+'</b><small>'+t(year?'365 jours|365 days|365 andro':'30 jours|30 days|30 andro')+'</small><p>'+fmt(p.quota)+' '+t('actions / mois|actions / month|asa / volana')+'<br>'+p.slots+' session'+(p.slots>1?'s':'')+'<br>ChatGPT MCP</p>'+(internal?(i?B('buy-'+i,t('Tester|Test|Andramo')+' '+p.name,i===2?'primary':'',!(state.stripe||state.paypal)||demo?'disabled':''):A('dashboard',t(names.dashboard),'btn')):A(i?'billing':'login',t(i?'Choisir|Choose|Safidio':'Commencer|Get started|Hanomboka')+' ↗','btn '+(i===2?'primary':'')))+'</article>').join('')+'</div>'+(internal?notice(t('Sandbox uniquement. Les offres expirent automatiquement. Les boutons payants exigent un fournisseur de test configuré.|Sandbox only. Plans expire automatically. Paid buttons require a configured test provider.|Andrana ihany. Mila kaonty sandbox ahafahana mampiasa ny bokotra.')):'')+'</section>'
}
function home(){return '<section class="hero"><div><span class="kicker">Browser Agent AI &nbsp; / &nbsp; MCP</span><h1>Browse smarter.<br><em>Achieve more.</em></h1><p>'+t('Pilotez un navigateur depuis ChatGPT. Explorez des pages, extrayez les informations utiles et suivez chaque action dans votre espace Nanou.|Control a browser from ChatGPT. Explore pages, extract useful details and track every action in your Nanou workspace.|Fehezo avy ao amin’ny ChatGPT ny navigateur. Mitadiava vaovao ary araho ao amin’ny Nanou ny asa rehetra.')+'</p><div class="flex cta">'+A('login',t('Commencer gratuitement|Get started free|Hanomboka maimaim-poana')+' <span class="arrow">↗</span>','btn primary')+B('demo','▷ '+t('Voir la démo|Try Nanou Browser|Hijery demo'))+'</div><div class="hint">'+t('100 actions par mois · Aucun paiement réel en Preview|100 monthly actions · No live payments in Preview|Asa 100 isam-bolana · Tsy misy tena fandoavana')+'</div></div><div class="art" aria-hidden="true"><canvas></canvas><div class="tag one"><i class="led"></i> Browser AI</div><div class="tag two">〈/〉 &nbsp; MCP</div></div></section><div class="featureline">'+[['browser','Sessions isolées|Isolated sessions|Session mitokana'],['integrations','Compatible MCP|MCP compatible|Mifanaraka MCP'],['usage','Suivi des quotas|Quota tracking|Fanaraha-maso'],['security','Accès contrôlé|Access control|Fiarovana']].map(([k,l])=>'<div>'+icon(k)+t(l)+'</div>').join('')+'</div>'+features()+playground()+pricing()+'<section class="band"><h2>FAQ</h2>'+[
 ['Comment essayer Nanou ?|How can I try Nanou?|Ahoana no hanandramana?', 'La démo fonctionne sans compte. Le navigateur distant nécessite un compte et un moteur MCP configuré.|Use the demo without an account. Remote browsing requires a configured account and MCP engine.|Tsy mila kaonty ny demo. Mila kaonty sy MCP ny tena navigateur.'],
 ['Quelles données sont conservées ?|What is stored?|Inona no tehirizina?', 'Le suivi des quotas conserve les types d’action, dates et durées. Les captures sont affichées sans être enregistrées dans le journal.|The usage log records action types, dates and durations. Screenshots stay out of the log.|Karazana asa, daty ary faharetana no voatahiry. Tsy voarakitra ny sary.'],
 ['Comment utiliser ChatGPT ?|How to use ChatGPT?|Ahoana ny fampiasana ChatGPT?', 'Ajoutez le serveur HTTPS /mcp depuis un espace compatible puis autorisez la connexion.|Add the HTTPS /mcp server from a supported workspace and authorize the connection.|Ampifandraiso amin’ny espace mifanaraka ny serveur HTTPS /mcp.']].map(([q,a])=>'<details><summary>'+t(q)+'</summary><p>'+t(a)+'</p></details>').join('')+'<div class="flex cta">'+A('documentation',t('Connecter ChatGPT|Connect to ChatGPT|Ampifandraiso ChatGPT')+' ↗','btn primary')+A('pricing',t('Voir les tarifs|View pricing|Hijery sarany'),'btn')+'</div></section>'}
function table(head,rows){return '<div class="table"><table><thead><tr>'+head.map(x=>'<th>'+t(x)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(v=>'<td>'+E(v)+'</td>').join('')+'</tr>').join('')+'</tbody></table>'+(rows.length?'':'<p class="hint">'+t('Aucune donnée|No data|Tsy misy angona')+'</p>')+'</div>'}
const metric=(l,n,d='')=>panel('<small>'+t(l)+'</small><strong class="num">'+E(n)+'</strong><small>'+E(d)+'</small>')
function windowDates(){
 const end=range?Date.now():Date.parse(dates[1]+'T23:59:59Z'),start=range?Date.parse(date(end))-(range-1)*864e5:Date.parse(dates[0])
 return [start,end]
}
function graph(values,labels){
 const max=Math.max(...values,1),y=n=>Math.round(167-135*n/max),x=i=>Math.round(40+590*i/Math.max(1,values.length-1)),line=values.map((v,i)=>x(i)+','+y(v)).join(' ')
 return '<svg role="img" aria-label="'+E(t(names.usage))+'" class="chart" viewBox="0 0 660 206"><defs><linearGradient id="fade" x2="0" y2="1"><stop stop-color="#ff6500" stop-opacity=".35"/><stop offset="100%" stop-color="#ff6500" stop-opacity="0"/></linearGradient></defs>'+[0,.5,1].map(i=>'<path d="M40 '+y(i*max)+'h590" stroke="#333" stroke-dasharray="4 5"/><text x="0" y="'+(y(i*max)+4)+'">'+Math.round(i*max)+'</text>').join('')+'<polygon points="40,167 '+line+' '+x(values.length-1)+',167" fill="url(#fade)"/><polyline stroke="#ff6500" stroke-width="3" fill="none" points="'+line+'"/>'+values.map((v,i)=>'<circle data-point="'+E(labels[i]+' · '+v)+'" cx="'+x(i)+'" cy="'+y(v)+'" r="4" tabindex="0" fill="#ff8c00"><title>'+E(labels[i]+' · '+v)+'</title></circle>'+(i%Math.ceil(values.length/5)===0?'<text x="'+x(i)+'" text-anchor="middle" y="195">'+E(labels[i].slice(-5))+'</text>':'')).join('')+'</svg><output id="point" class="hint">'+E(labels.at(-1)||'—')+' · '+(values.at(-1)||0)+'</output>'
}
const filter=x=>{const [s,e]=windowDates();return x.at>=s&&x.at<=e}
function usage(a){
 const [s,end]=windowDates(),n=1+Math.floor((end-s)/864e5),events=a.events.filter(filter),ok=events.filter(x=>x.state==='ok')
 const bucket=mode==='weekly'?7:mode==='monthly'?30:1
 let labels=Array.from({length:Math.ceil(n/bucket)},(_,i)=>date(s+i*bucket*864e5)),values=labels.map((d,i)=>{
 const match=x=>x.at>=s+i*bucket*864e5&&x.at<s+(i+1)*bucket*864e5
 const xs=events.filter(match),good=xs.filter(x=>x.state==='ok')
 if(mode==='success')return xs.length?Math.round(100*good.length/xs.length):0
 if(mode==='spend')return a.orders.filter(x=>x.status==='paid'&&filter(x)&&match(x)).reduce((v,x)=>v+x.amount,0)/100
 if(mode==='remaining')return Math.max(0,(state.plans||offers)[a.plan].quota+a.bonus-ok.filter(x=>date(x.at).slice(0,7)===d.slice(0,7)&&x.at<s+(i+1)*bucket*864e5).reduce((n,e)=>n+e.cost,0))
 if(mode==='bytes')return Math.round(good.reduce((n,e)=>n+(e.bytes||0),0)/1024)
 if(mode==='captures')return good.filter(x=>x.op==='capture').length
 if(mode==='open')return good.filter(x=>x.op==='open').length
 if(mode==='time')return Math.round(good.reduce((v,x)=>v+(x.duration||0),0)/1000)
 if(mode==='credits')return ok.filter(x=>x.at<s+(i+1)*bucket*864e5).reduce((v,x)=>v+x.cost,0)
 return good.length
 })
 if(mode==='ops'){labels=[...new Set(events.map(x=>x.op))];values=labels.map(op=>events.filter(x=>x.op===op).length)}
 const plan=(state.plans||offers)[a.plan],total=plan.quota+a.bonus,ratio=Math.floor(a.used/total*100),left=Math.max(0,total-a.used)
 const days=projectedDays(a,plan,new Date().getUTCDate())
 return '<div class="metrics">'+metric('Crédits utilisés|Credits used|Crédit lany',fmt(a.used),ratio+' % · '+plan.name)+metric('Restants|Remaining|Sisa',fmt(left),'/ '+fmt(total))+metric('Sessions actives|Active sessions|Session velona',a.sessions.length,'/ '+plan.slots)+metric('Expiration|Expires|Fahataperana',a.end?date(a.end).slice(5):'—',date(a.end))+'</div><progress aria-label="Quota" value="'+Math.min(100,ratio)+'" max="100"></progress><p class="hint">'+t('Prochaine remise à zéro UTC|Next UTC reset|Fanavaozana UTC')+' · '+date(Date.UTC(new Date().getUTCFullYear(),new Date().getUTCMonth()+1,1))+' · '+t('Autonomie estimée en jours|Estimated days left|Andro tombanana')+' '+(days??'—')+'</p>'+(ratio>=50?notice('Quota ≥ '+[100,90,80,50].find(v=>ratio>=v)+' %'):'')+'<div class="box"><div class="bar"><h2 class="subhead">'+t(names.usage)+'</h2><div class="flex"><select id="metric" aria-label="Graph">'+opts([['actions','Actions / 24h'],['weekly','Actions / 7j'],['monthly','Actions / 30j'],['credits',t('Crédits cumulés|Credits used|Crédit lany')],['ops','Actions'],['success',t('Réussite|Success|Vita')+' %'],['time','Sessions (s)'],['spend','USD'],['remaining',t('Solde estimé sur la période|Estimated period balance|Tombana sisa')],['bytes',t('Réponses API|API responses|Valin’ny API')+' (KiB)'],['open','Sessions'],['captures',t('Captures|Screenshots|Sary')]],mode)+'</select><select id="range" aria-label="Date">'+opts([[1,t('Aujourd’hui|Today|Androany')],[7,'7 d'],[30,'30 d'],[90,'90 d'],[0,t('Personnalisé|Custom|Safidy')]],range)+'</select></div></div>'+(!range?'<div class="flex"><input aria-label="Start" id="from" type="date" value="'+dates[0]+'"><input aria-label="End" id="to" type="date" value="'+dates[1]+'">'+B('dates','OK')+'</div>':'')+graph(values,labels)+'</div><div class="metrics">'+metric('Réussies|Completed|Vita',ok.length)+metric('Échecs|Failed|Tsy vita',events.filter(x=>['expired','failed'].includes(x.state)).length)+metric('Temps moyen|Average time|Fotoana',Math.round(ok.reduce((v,x)=>v+x.ms,0)/(ok.length||1))+' ms')+metric('Réponses|Responses|Valiny',Math.round(ok.reduce((v,x)=>v+x.bytes,0)/1024)+' KB')+'</div>'+history(a,8)
}
const exportUI=()=>'<div class="flex">'+B('csv','↓ CSV')+B('pdf','PDF ↗')+'</div>'
function history(a,n=1000){return panel('<div class="bar"><h2 class="subhead">'+t(names.history)+'</h2>'+exportUI()+'</div>'+table(['Date','Action','Statut|Status|Sata','ms','Crédits|Credits|Crédit'],a.events.filter(x=>n>8||filter(x)).slice(0,n).map(e=>[date(e.at),e.op,e.state,e.ms??'—',e.state==='ok'?e.cost:0])))}
const commands={open:'Ouvrir|Open|Sokafy',search:'Rechercher|Search|Karohy',snapshot:'Lire|Read|Vakio',capture:'Capture|Screenshot|Alaivo sary',navigate:'Aller|Go|Mandehana',tabs:'Onglets|Tabs|Kiheba',tab:'Nouvel onglet|New tab|Kiheba vaovao',switch:'Changer|Switch|Ovay',drop:'Fermer l’onglet|Close tab|Hidio ny kiheba',controls:'Champs|Fields|Saha',fill:'Remplir|Fill|Fenoy',back:'Retour|Back|Miverina',reload:'Actualiser|Reload|Havaozy',pause:'Pause|Pause|Aato',resume:'Reprendre|Resume|Tohizo',close:'Fermer|Close|Hidio'}
function browser(a){
 const ops=['open','search','snapshot','capture','navigate','tabs','tab','switch','drop','controls','fill','back','reload','pause','resume','close']
 return (!demo&&!state.mcp?notice(t('Moteur MCP non configuré.|MCP engine not configured.|Tsy voaomana ny MCP.')):'')+'<div class="console"><div class="bar"><span class="micro">NANOU / '+(busy?'RUNNING':demo?'DEMO':state.mcp?'MCP':'OFFLINE')+'</span>'+icon('browser')+'</div><div class="pad stack"><label>Session<select id="sid">'+(a.sessions.length?opts(a.sessions.map(s=>[s.id,s.id.slice(0,10)+(s.paused?' · paused':'')]),selected):'<option value="">—</option>')+'</select></label><label>URL<input id="url" type="url" value="https://example.org/"></label><div class="split"><label>'+t('Recherche ou texte public|Search or public text|Fikarohana na soratra')+'<input id="text" maxlength="500"></label><label>'+t('Sélecteur ou ID onglet|Selector or tab ID|ID pejy')+'<input id="target"></label></div><small>'+t('Ne saisissez aucun secret. Les données des pages sont non fiables.|Never enter secrets. Page contents are untrusted.|Aza manoratra tsiambaratelo.')+'</small><div class="flex">'+ops.map(op=>B('op-'+op,t(commands[op]),op==='open'?'primary':'',busy||!demo&&!state.mcp||!['search','open'].includes(op)&&!a.sessions.length?'disabled':'')).join('')+'</div><output id="results">'+E(output||'› Ready')+'</output>'+(shot?'<img alt="Browser capture" src="data:image/png;base64,'+E(shot)+'">':'')+'</div></div>'
}
const info={
 documentation:['Connecter ChatGPT|Connect ChatGPT|Hampifandray ChatGPT','Depuis un espace compatible, ajoutez l’URL HTTPS du service Nanou suivie de /mcp. Autorisez OAuth sur le domaine du fournisseur. Lancez browser_open_ui puis ouvrez une page avec browser_session_create. Terminez par browser_session_close.|In a supported workspace add the HTTPS address of the Nanou service ending in /mcp. Authorize OAuth on the provider site. Run browser_open_ui, browser_session_create and finally browser_session_close.|Ampidiro ny adiresy HTTPS an’ny Nanou miafara amin’ny /mcp. Ekeo ao amin’ny mpamatsy ny OAuth. Ampiasao browser_open_ui, browser_session_create ary browser_session_close.','Le portail et le moteur MCP sont deux services distincts. Le quota du portail ne couvre pas les appels directs au moteur.|Portal quotas apply only to calls made through the portal. The MCP server is a separate service.|Ny asa mandalo eto ihany no isaina amin’ny quota. Hafa ny serveur MCP.'],
 privacy:['Vos données|Your data|Angonao','Le profil, les sessions, les demandes d’assistance et le journal de consommation sont conservés dans la base configurée. Le journal est limité aux 1 000 dernières opérations terminées, hors réservations en cours.|Profiles, sessions, tickets and usage are stored in the configured database. The log keeps the latest 1,000 operations and pending reservations.|Voatahiry ny kaonty, session, hafatra ary asa 1 000 farany.','Le mode démo vit dans la mémoire de cet onglet. Seule la langue est mémorisée localement.|Demo activity stays in this tab. Only language is stored locally.|Ny fiteny ihany no tehirizina eto.'],
 terms:['Conditions de test|Preview terms|Fepetra andrana','Accès de validation uniquement. Utilisez des pages publiques autorisées. Toute opération sensible reste sous votre contrôle. Les prix sont indicatifs.|For testing only. Use permitted public pages. You control sensitive actions. Prices are indicative.|Andrana ihany. Pejy ampahibemaso nahazoana alalana ihany no ampiasao. Mbola tombana ny sarany.'],
 refund:['Remboursements|Refunds|Famerenam-bola','Aucun encaissement réel. Un remboursement intégral confirmé en Sandbox retire les droits liés à cette commande. Pour un test, indiquez sa référence au support.|No real charges. A confirmed full sandbox refund removes that order’s entitlement. Provide the order reference to support.|Tsy misy vola tena alaina. Esorina ny tolotra rehefa voamarina ny famerenam-bola andrana.'],
 security:['Vos accès|Your access|Fiarovana','Utilisez la double authentification du fournisseur Google. Ne transmettez aucun secret dans le chat. Révoquez vos autres sessions dans les paramètres.|Enable two-step verification at Google. Keep secrets out of chat. Revoke other sessions in settings.|Ampiasao ny fanamarinana roa sosona ao amin’ny Google. Aza mizara tsiambaratelo.'],
 'api-keys':['Accès MCP|MCP access|Fidirana MCP','Les clés du serveur ne sont jamais transmises au navigateur. Les autorisations OAuth sont gérées auprès du fournisseur.|Server keys stay off the browser. Manage OAuth grants at the provider.|Tsy aseho eto ny lakilen’ny serveur. Ao amin’ny mpamatsy no tantanana ny OAuth.']}
function login(){return '<div class="center band stack">'+panel(icon('security')+title('login')+'<p>'+t('Retrouvez vos sessions, vos quotas et vos factures de test.|Access sessions, usage and test invoices.|Jereo ny session sy ny quota ary ny faktiora.')+'</p><div class="flex">'+(state.account?A('dashboard',t(names.dashboard),'btn primary'):state.google?'<a class="btn primary" href="/api/google">Google ↗</a>':notice(t('Google OAuth à configurer sur cette Preview.|Google OAuth is not configured here.|Mbola mila fanamboarana Google OAuth.')))+B('trial',t('Explorer la démo|Explore demo|Hijery demo'),'primary')+(state.local?B('guest','Local QA'):'')+'</div>')+'</div>'}
function publicView(k){
 if(k==='login')return login()
 if(k==='pricing')return pricing()
 if(k==='features')return features()+playground()
 if(k==='status')return '<div class="band">'+title(k)+table(['Service','Configuration'],['API','google','mcp','stripe','paypal'].map(x=>[x,x==='API'?state.online?'Online':'Offline':state[x]?t('Configuré|Configured|Voarindra'):t('Indisponible|Unavailable|Tsy misy')]))+'</div>'
 if(k==='support')return '<div class="center band">'+title(k)+(!state.account||demo?login():panel('<label>Message<textarea id="ticket" rows="5" maxlength="800"></textarea></label>'+B('ticket',t('Envoyer|Send|Alefa'),'primary')+table(['Date','Message','Status'],state.account.tickets.map(x=>[date(x.at),x.message,x.resolved?'OK':'…']))))+'</div>'
 if(k==='integrations')k='documentation'
 const d=info[k];return d?'<div class="center band stack"><span class="kicker">NANOU / '+t(names[k])+'</span><h2>'+t(d[0])+'</h2>'+d.slice(1).map(x=>'<p>'+t(x)+'</p>').join('')+A('support',t(names.support)+' ↗','btn')+'</div>':'<div class="band"><h1>404</h1>'+A('','NANOU →','btn')+'</div>'
}
function finances(users){
 if(state.account.role==='support')return ''
 const orders=users.flatMap(u=>u.orders||[])
 const totals=orders.filter(o=>o.status==='paid')
 const today=date(Date.now()),months=Array.from({length:12},(_,i)=>{let d=new Date();return date(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+i-11,1)).slice(0,7)})
 const revenue=period=>totals.filter(o=>date(o.settled||o.at).startsWith(period)).reduce((n,o)=>n+o.amount,0)/100
 return panel('<div class="bar"><h2 class="subhead">'+t('Encaissements nets · USD test|Net receipts · test USD|Vola voaray · USD andrana')+'</h2>'+exportUI()+'</div>'+graph(months.map(revenue),months)+table(['UTC','USD'],[today,today.slice(0,7),today.slice(0,4)].map(k=>[k,revenue(k)]))+table(['Statut|Status|Sata','Transactions'],['pending','paid','failed','refunded'].map(k=>[k,orders.filter(x=>x.status===k).length]))+notice(t('Coûts Cloud et marge non mesurés.|Cloud costs and margin not measured.|Tsy mbola voarefy ny fandaniana Cloud sy tombony.')))
}
function adminPanel(){
 if(demo||!admin)return notice('403 · '+t('Accès réservé|Restricted|Voafetra'))
 const users=admin.users,paid=users.flatMap(u=>u.orders||[]).filter(o=>o.status==='paid')
 return '<div class="metrics">'+metric('Comptes|Accounts|Kaonty',users.length)+metric('Abonnements|Plans|Tolotra',users.filter(x=>x.plan).length)+metric('Sessions',users.reduce((s,u)=>s+(u.sessions||0),0))+metric('USD · Sandbox',paid.reduce((s,o)=>s+o.amount,0)/100)+'</div>'+finances(users)+panel('<label>'+t('Recherche|Search|Fikarohana')+'<input id="find"></label><div id="users">'+users.map((u,i)=>'<article><h3>'+E(u.name)+'</h3><small>'+E(u.role)+' · '+E(u.used||0)+'</small><div class="flex">'+(state.account.role!=='support'?B('suspend-'+i,t(u.suspended?'Réactiver|Reactivate|Avereno':'Suspendre|Suspend|Aato'))+B('credit-'+i,'+ Crédits'):'')+'</div>'+u.tickets.map((x,j)=>'<p>'+E(x.message)+'</p>'+(x.resolved?'✓':B('resolve-'+i+'-'+j,'✓'))).join('')+'</article>').join('')+'</div>')+(state.account.role==='owner'?panel('<h3>'+t(names.pricing)+'</h3><select id="offer" aria-label="Plan">'+opts(state.plans.map((x,i)=>[i,x.name]),1)+'</select>'+['price','quota','slots'].map(k=>'<label>'+k+'<input type="number" id="'+k+'" value="'+state.plans[1][k]+'"></label>').join('')+B('plan',t('Enregistrer|Save|Tehirizo'),'primary')+'<h3>'+t('Coût par action|Action cost|Vidin’ny asa')+'</h3><select id="cost-op" aria-label="Action">'+opts(Object.keys(commands).filter(k=>!['close','pause'].includes(k)).map(k=>[k,t(commands[k])]),'open')+'</select><label>'+t('Crédits|Credits|Crédit')+'<input id="cost-value" type="number" min="1" max="1000"></label>'+B('cost',t('Appliquer|Apply|Ampiharo'))+'<h3>'+t('Promotions · 30 jours|Coupons · 30 days|Fihenam-bidy · 30 andro')+'</h3>'+table(['Code','%','Fin|End|Fiafarana'],admin.promos.map(p=>[p.code,p.percent,date(p.until)]))+'<label>Code<input id="coupon" maxlength="24"></label><label>% (0 = '+t('désactiver|disable|ajanony')+')<input id="pct" type="number" min="0" max="80"></label>'+B('promo',t('Enregistrer|Save|Tehirizo'))):'')+table(['Date','Action','Motif|Reason|Antony'],admin.audit.map(x=>[date(x.at),x.action,x.reason]))
}
function inside(k,a){
 if(k==='admin')return adminPanel()
 if(k==='dashboard'||k==='usage')return usage(a)
 if(k==='browser')return browser(a)
 if(k==='sessions')return panel(table(['Session','Date','Status'],a.sessions.map(s=>[s.id.slice(0,10),date(s.at),s.paused?'Paused':'Running']))+A('browser',t(names.browser)+' ↗','btn'))
 if(k==='billing')return pricing(true)
 if(k==='payments'||k==='invoices')return panel('<div class="bar"><h3>Sandbox</h3>'+exportUI()+'</div>'+table(['Réf.','Date','Plan','USD','Status'],a.orders.map(x=>[x.id,date(x.at),x.name,x.amount/100,x.status]))+a.orders.filter(x=>x.status==='pending'&&x.provider==='paypal').map(x=>B('sync-'+x.id,t('Vérifier PayPal Sandbox|Check PayPal Sandbox|Hamarino PayPal Sandbox'))).join('')+a.orders.filter(x=>x.status==='paid').map(x=>B('invoice-'+x.id,'PDF · '+E(x.id.slice(0,8)))).join(''))
 if(k==='history')return history(a)
 if(k==='settings')return panel('<h3>'+E(a.name)+'</h3><p>'+E(a.role)+'</p><code>'+E(a.id)+'</code>'+table(['Session','Expiration'],devices.map(x=>[x.current?'● '+x.key:x.key,date(x.expiry)]))+'<div class="flex">'+(demo?'':B('revoke',t('Fermer les autres sessions|Revoke other sessions|Akatona ny session hafa')))+B('logout',t('Déconnexion|Sign out|Hivoaka'))+(demo?'':B('delete',t('Supprimer le compte|Delete account|Fafao ny kaonty')) )+'</div>')
 return publicView(k)
}
function shell(k){
 const a=demo?trial:state.account
 if(!a)return login()
 const restricted=!['owner','admin','support'].includes(a.role)
 return '<div class="shell">'+B('side','☰ '+t(names[k]),'mobile','aria-expanded="false"')+'<aside>'+paths.filter(x=>x!=='admin'||!restricted).map((p,i)=>([0,5,8].includes(i)?'<p class="micro">'+[t('Espace|Workspace|Sehatra'),t('Facturation|Billing|Fandoavana'),t('Compte|Account|Kaonty')][[0,5,8].indexOf(i)]+'</p>':'')+A(p,icon(p)+t(names[p]))).join('')+'</aside><section class="stack">'+(demo?notice(t('Démonstration · Données simulées|Demo · Simulated data|Andrana · Angona santionany')+' '+B('exit','×','subtle','aria-label="Exit demo"')):'')+'<div class="bar"><h1>'+t(names[k])+'</h1><span class="pill">'+E(a.name)+' · '+(demo?'Demo':state.mcp?'MCP configured':'MCP offline')+'</span></div>'+inside(k,a)+'</section></div>'
}
function render(){
 cancelAnimationFrame(draw);document.documentElement.lang=lang
 const k=page.slice(1);document.title='NANOU · '+(names[k]?t(names[k]):'Browser Agent AI')
 root.innerHTML='<div class="wrap">'+nav()+'<main id="main">'+(!k?home():paths.includes(k)?shell(k):publicView(k))+'</main>'+foot()+'</div>';globe()
 if(offline)document.querySelectorAll('.brand img').forEach(x=>x.src=window.NANOU_MARK)
}
async function load(){
 try{state={...await request('me'),online:true}}catch{state={plans:offers,online:false}}
 admin=null;devices=[]
 if(!demo&&state.account){
  if(['/history','/dashboard','/usage'].includes(page)){
   const saved=await request('ledger').catch(()=>[])
   const seen=new Set(state.account.events.map(e=>e.id))
   state.account.events.push(...saved.filter(e=>!seen.has(e.id)))
  }
  if(page==='/settings')devices=await request('devices').catch(()=>[])
  if(page==='/admin')admin=await request('admin').catch(()=>null)
 }
 render()
}
async function go(path){
 if(!offline)historyAPI.pushState(null,'',path)
 else location.hash=path
 page=path;output=shot='';scrollTo(0,0);await load()
}
const historyAPI=window.history
window.onpopstate=()=>{page=offline?location.hash.slice(1)||'/':location.pathname;load()}
function download(){
 const rows=[...document.querySelectorAll('tr')].map(tr=>[...tr.children].map(x=>{let s=x.textContent;if(/^[\s]*[=+@-]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"'}).join(','))
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+rows.join('\r\n')],{type:'text/csv'}));a.download='nanou-'+date(Date.now())+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
async function run(op){
 if(busy)return
 const session=$('#sid').value,target=$('#target').value,url=$('#url').value,text=$('#text').value
 if(op==='fill'&&!confirm(t('Remplir le champ public sans soumettre ?|Fill the public field without submitting?|Hampiditra soratra tsy misy fandefasana?')))return
 const b={id:crypto.randomUUID(),op,session,url,text,target,tab:target,confirm:op==='fill'}
 busy=true;shot='';output='Running…';render()
 try{if(demo){
  const s=trial.sessions.find(s=>s.id===session)
  if(op==='open'){if(trial.sessions.length)throw Error('Demo · 1 session');trial.sessions.push({id:b.id,at:Date.now()});selected=b.id}
  if(op==='close')trial.sessions=[]
  if(s&&['pause','resume'].includes(op))s.paused=op==='pause'
  output='DEMO · '+op+' · example.org\n'+(op==='snapshot'?'Example Domain':op==='close'?'Closed':op==='pause'?'Paused':'Simulated response')
  trial.events.unshift({id:b.id,at:Date.now(),op,state:'ok',ms:12,cost:1,bytes:0});trial.used++
 }else{
  const res=await request(op==='pause'?'pause':'run',b)
  shot=res.image||'';output=shot?'PNG':JSON.stringify(res,null,2).slice(0,15000)
 }
 }catch(e){output=e.message}finally{busy=false;await load()}
}
function invoice(id){
 const a=demo?trial:state.account,o=a.orders.find(x=>x.id===id&&x.status==='paid');if(!o)return
 const modal=document.createElement('dialog');modal.innerHTML='<h2>NANOU · Sandbox</h2><p>'+t('Spécimen sans valeur fiscale|Test receipt only|Faktiora andrana')+'</p>'+table(['Réf.','Date','Plan','USD'],[[o.id,date(o.at),o.name,o.amount/100]])+'<p>'+E(a.name)+'</p>'+B('print','PDF')+B('dismiss','×')
 document.body.append(modal);modal.onclose=()=>modal.remove();modal.showModal()
}
async function act(key,el){
 const [op,i,j]=key.split('-')
 if(key==='menu'||key==='side'){el.setAttribute('aria-expanded',$(key==='menu'?'nav':'aside').classList.toggle('open'));return}
 if(key==='demo')return $('#demo').scrollIntoView()
 if(key==='sample'){$('#terminal').textContent='› '+$('#sample').value+'\n'+({snapshot:'Example Domain\nThis domain is for use in documentation examples.',tabs:'01  example.org  •  active',status:'session   demo-01\nstatus    connected'})[$('#sample').value];return}
 if(key==='annual'){year=!year;render();return}
 if(key==='trial'){demo=true;return go('/dashboard')}
 if(key==='exit'||key==='logout'&&demo){demo=false;trial.sessions=[];output=shot=selected='';admin=null;devices=[];return go('/')}
 if(key==='dates'){const f=$('#from').value,to=$('#to').value;if(!f||!to||f>to||Date.parse(to)-Date.parse(f)>365*864e5)throw Error('1–366 d');dates=[f,to];return render()}
 if(key==='csv')return download()
 if(key==='dismiss')return el.closest('dialog').close()
 if(['pdf','print'].includes(key))return print()
 if(op==='invoice')return invoice(key.slice(8))
 if(op==='op')return run(i)
 if(demo)throw Error(t('Démo uniquement|Demo only|Andrana ihany'))
 if(op==='sync'){
  if(!confirm(t('Vérifier et capturer le paiement PayPal Sandbox approuvé ?|Check and capture approved PayPal Sandbox payment?|Hamarino sy raiso ny fandoavana andrana PayPal?')))return
  await request('paypal-sync',{order:key.slice(5),confirm:true});return load()
 }
 if(op==='buy'){
  const provider=$('#provider')?.value;if(!provider)return
  const promo=$('#promo')?.value.trim()||'',{amount}=await request('quote',{plan:+i,annual:year,promo})
  if(!confirm(provider+' Sandbox · '+state.plans[i].name+' · USD '+(amount/100).toFixed(2)+' ?'))return
  const data=await request('checkout',{provider,promo,amount,confirm:true,annual:year,plan:+i});location.assign(data.url);return
 }
 if(['logout','guest','revoke','delete','ticket'].includes(key)){
  if(key==='delete'&&prompt('DELETE')!=='DELETE')return
  await request(key==='ticket'?'support':key,{message:$('#ticket')?.value,confirm:key==='delete'?'DELETE':undefined});output=shot=selected='';admin=null;devices=[];toast('✓');return go(key==='guest'?'/dashboard':['logout','delete'].includes(key)?'/login':page)
 }
 if(['credit','suspend','resolve','plan','cost','promo'].includes(op)){
  const reason=prompt('Reason / Motif / Antony');if(!reason)return
  const b={reason,action:op,id:admin.users[i]?.id,ticket:admin.users[i]?.tickets[j]?.id}
  if(op==='promo'){b.code=$('#coupon').value.trim().toUpperCase();b.percent=Number($('#pct').value)}
  if(op==='cost'){b.op=$('#cost-op').value;b.cost=Number($('#cost-value').value)}
  if(op==='credit')b.amount=Number(prompt('Crédits'))
  if(op==='plan')for(const k of ['offer','price','quota','slots'])b[k==='offer'?'plan':k]=Number($('#'+k).value)
  await request('admin',b);return load()
 }
}
document.addEventListener('click',e=>{
 const el=e.target.closest('[data-nav],[data-act]');if(!el||e.metaKey||e.ctrlKey)return;e.preventDefault()
 if('nav'in el.dataset){go('/'+el.dataset.nav);return}
 if(el.disabled)return;el.disabled=true;act(el.dataset.act,el).catch(x=>toast(x.message)).finally(()=>el.disabled=false)
})
document.addEventListener('change',e=>{const {id,value}=e.target
 if(id==='lang'){lang=value;pref('lang',lang)}else if(id==='metric')mode=value
 else if(id==='range'){range=+value;if(!range)dates=[date(Date.now()-6*864e5),date(Date.now())]}
 else if(id==='sid'){selected=value;return}
 else if(id==='offer'){for(let k of ['price','quota','slots'])$('#'+k).value=state.plans[+value][k];return}
 else return;render()
})
document.addEventListener('input',e=>{if(e.target.id==='find')document.querySelectorAll('#users article').forEach(x=>x.hidden=!x.innerText.toLowerCase().includes(e.target.value.toLowerCase()))})
for(let event of ['pointerover','focusin'])document.addEventListener(event,e=>{if(e.target.dataset?.point)$('#point').textContent=e.target.dataset.point})
if(!offline&&'serviceWorker'in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{})
load()
