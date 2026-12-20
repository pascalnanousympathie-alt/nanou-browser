import {createRequire} from 'node:module'
import {pathToFileURL} from 'node:url'
import assert from 'node:assert/strict'
const {chromium}=createRequire(import.meta.url)('playwright-core')
const browser=await chromium.launch({executablePath:process.env.CHROME,chromiumSandbox:true})
const p=await browser.newPage({reducedMotion:'reduce'});p.setDefaultTimeout(60000)
const errors=[];p.on('pageerror',x=>errors.push(x.message))
const locator=s=>p.locator(s).first()
const click=s=>locator(s).click()
const act=k=>click('[data-act="'+k+'"]'),go=k=>click('[data-nav="'+k+'"]')
const check=async ()=>{const over=await p.evaluate(()=>document.documentElement.scrollWidth-innerWidth);assert.ok(over<=1,'overflow '+over+' '+p.url())}
async function audit(){
 await p.addScriptTag({path:'node_modules/axe-core/axe.min.js'})
 console.log('AXE',JSON.stringify(await p.evaluate(async()=> (await axe.run()).violations.map(x=>[x.id,x.nodes.slice(0,3).map(n=>n.target)]))))
}
try{
 for(const [width,height] of (process.env.AUDIT_ONLY?[[1366,768]]:[[ 1366,768],[360,800],[390,844],[768,1024],[1920,1080]])){
 await p.setViewportSize({width,height})
 await p.goto(pathToFileURL(process.cwd()+'/Nanou-Preview.html').href)
 await locator('canvas').waitFor()
 await check()
 if([390,1366].includes(width))await p.screenshot({path:'../home'+width+'.png'})
 if(width===1366)await audit();await act('sample');assert.match(await locator('output').innerText(),/Example Domain/)
 await go('login');await act('trial');await locator('#range').waitFor()
 await check();await locator('#range').selectOption('7')
 await locator('#metric').selectOption('success')
 if(width===1366){await audit();await p.screenshot({path:'../dashboard.png'})}
 for(const key of ['browser','sessions','history','usage','billing','invoices','settings','integrations']){
 if(width<861)await act('side')
 await go(key);await check()
 if(key==='browser'){await act('op-open');await act('op-snapshot');assert.match(await locator('#results').innerText(),/Example Domain/);await act('op-close')}
 }
 await locator('#lang').selectOption('mg');await locator('#lang').selectOption('en');await locator('#lang').selectOption('fr')
 await act('exit');console.log('PASS',width,height)
 }
 assert.deepEqual(errors,[])
}finally{console.log('JS errors',errors.slice(0,4));await browser.close()}
