import pg from 'pg'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import {storage} from '../store.js'
import {mutate,fresh,reset,plans,reserve,settle,uid} from '../engine.js'
const url=process.env.NANOU_TEST_PG
assert.equal(new URL(url).hostname,'127.0.0.1')
const c=new pg.Client({connectionString:url})
await c.connect()
const mode=process.argv[2]
if(mode==='init'){
 assert.equal((await c.query("SELECT to_regclass('public.accounts') AS name")).rows[0].name,null)
 const sql=fs.readFileSync('schema.sql','utf8')
 await c.query(sql);await c.query(sql)
 const db=await storage(url),account=reset(fresh())
 account.used=99
 for(const id of ['one','two'])await c.query('INSERT INTO accounts VALUES($1,0,$2)',[id,JSON.stringify(account)])
 const ids=Array.from({length:8},uid)
 const results=await Promise.allSettled(ids.map(key=>mutate(db,'one',a=>reserve(a,{plans,costs:{}},'search',key))))
 assert.equal(results.filter(r=>r.status==='fulfilled').length,1)
 assert.equal(results.filter(r=>r.reason?.message==='Quota exhausted').length,7)
 await mutate(db,'one',a=>settle(a,a.events[0].id,true,null,250))
 const key=(await c.query('SELECT operation FROM movements')).rows[0].operation
 await mutate(db,'one',a=>{a.events=[];a.bonus=1})
 await assert.rejects(mutate(db,'one',a=>reserve(a,{plans,costs:{}},'search',key)),/Duplicate/)
 await db.close()
 console.log('PASS PostgreSQL migration, 8 concurrent writers, replay after eviction')
}else{
 const rows=async table=>(await c.query('SELECT * FROM '+table)).rows
 const accounts=await rows('accounts'),moves=await rows('movements')
 assert.equal(JSON.parse(accounts.find(x=>x.id==='one').payload).used,100)
 assert.equal(JSON.parse(accounts.find(x=>x.id==='two').payload).used,99)
 assert.equal(JSON.parse(moves[0].payload).state,'ok')
 await c.query('CREATE SCHEMA qa_copy')
 await c.query('SET search_path TO qa_copy')
 await c.query(fs.readFileSync('schema.sql','utf8'))
 for(const x of accounts)await c.query('INSERT INTO accounts VALUES($1,$2,$3)',[x.id,x.rev,x.payload])
 for(const x of moves)await c.query('INSERT INTO movements VALUES($1,$2,$3,$4)',[x.uid,x.operation,x.at_ms,x.payload])
 assert.deepEqual(await rows('movements'),moves)
 assert.deepEqual(await rows('accounts'),accounts)
 console.log('PASS restart, isolation, logical copy restored in separate schema')
}
await c.end()
