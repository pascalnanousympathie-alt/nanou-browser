import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
const origin='http://127.0.0.1:4298'
const server=spawn(process.execPath,['local.mjs'],{env:{PATH:process.env.PATH,PORT:'4298',NANOU_SQLITE:':memory:',NANOU_LOCAL_TEST:'1'}})
let browser
try{
 browser=await chromium.launch({executablePath:process.env.CHROME,chromiumSandbox:true})
 const context=await browser.newContext(),page=await context.newPage()
 page.setDefaultTimeout(20000)
 await page.goto(origin+'/login')
 await page.locator('[data-act=guest]').click()
 await page.waitForSelector('#metric')
 const me=await (await context.request.get(origin+'/api/me')).json()
 assert.ok(me.account.name.startsWith('Test '))
 assert.equal(me.account.used,0)
 assert.equal((await context.request.get(origin+'/api/admin')).status(),403)
 const dl=page.waitForEvent('download')
 await page.locator('[data-act=csv]').first().click()
 assert.match((await dl).suggestedFilename(),/csv$/)
 const pdf=await page.pdf()
 assert.equal(pdf.subarray(0,4).toString(),'%PDF')
 console.log('PASS local HTTP account, admin refusal, CSV, PDF')
 await context.setOffline(true)
 assert.equal(await page.evaluate(()=>fetch('/api/me').then(()=>true,()=>false)),false)
 await context.setOffline(false)
 await page.reload()
 await page.waitForSelector('#metric')
 assert.equal((await (await context.request.get(origin+'/api/me')).json()).account.id,me.account.id)
 await page.goto(origin+'/settings')
 await page.locator('[data-act=logout]').click()
 await page.waitForURL('**/login')
 assert.equal((await (await context.request.get(origin+'/api/me')).json()).account,null)
 console.log('PASS interrupted network, reconnect, logout')
}finally{
 await browser?.close()
 if(server.exitCode===null){server.kill();await once(server,'exit')}
}
