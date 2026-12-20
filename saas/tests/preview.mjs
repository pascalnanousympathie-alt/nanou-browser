import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
const url=process.env.PREVIEW_URL
assert.match(url,/^https:\/\/[a-f0-9]{24}--nanou-browser-ai-preview\.netlify\.app$/)
const browser=await chromium.launch({executablePath:process.env.CHROME,chromiumSandbox:true,...(process.env.HTTPS_PROXY?{proxy:{server:process.env.HTTPS_PROXY}}:{})})
try{
 const page=await browser.newPage({viewport:{width:390,height:844},reducedMotion:'reduce'})
 const errors=[]
 page.on('pageerror',e=>errors.push(e.name))
 const res=await page.goto(url,{timeout:60000})
 assert.equal(res.status(),200)
 await page.locator('canvas').waitFor()
 assert.ok(await page.locator('header img').evaluate(i=>i.naturalWidth>0))
 await page.locator('header [data-nav="login"]').click()
 await page.locator('[data-act="trial"]').click()
 await page.locator('#metric').waitFor()
 assert.equal(await page.evaluate(()=>location.pathname),'/dashboard')
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false)
 await page.context().setOffline(true)
 assert.equal(await page.evaluate(()=>fetch('/api/health').then(()=>true,()=>false)),false)
 await page.context().setOffline(false)
 const h=await page.evaluate(()=>fetch('/api/health').then(r=>r.json()))
 assert.ok(h.preview)
 console.log('PASS mobile dashboard demo / offline / reconnect')
 await page.setViewportSize({width:1366,height:768})
 await page.goto(url+'/admin')
 await page.locator('[data-act="trial"]').waitFor()
 assert.equal(await page.locator('#users').count(),0)
 assert.deepEqual(errors,[])
 console.log('PASS desktop anonymous admin guard')
}finally{await browser.close()}
